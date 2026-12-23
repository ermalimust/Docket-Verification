package app

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"sort"
	"strings"
	"sync"

	abci "github.com/cometbft/cometbft/abci/types"
	cryptoencoding "github.com/cometbft/cometbft/crypto/encoding"
	"github.com/cometbft/cometbft/version"

	"accuchain/tdsc/cometbft/workpolicy"
)

const (
	StateSchema              = "accuchain-cometbft-scheduler-state-1"
	ProposalCommitmentSchema = "accuchain-cometbft-proposal-commitment-1"
	SchedulerEventType       = "accuchain.scheduler.v1"
	SchedulerStateKey        = "state_b64"
	Baseline                 = int64(1)
	WorkCap                  = int64(64)
	AppVersion               = uint64(1)
	invalidTxCode            = uint32(1)
)

type ProposalCommitment struct {
	Schema  string `json:"schema"`
	Height  int64  `json:"height"`
	AppHash string `json:"app_hash"`
}

type ValidatorState struct {
	Address  string `json:"address"`
	Work     int64  `json:"work"`
	Weight   int64  `json:"weight"`
	Priority int64  `json:"priority"`
}

type State struct {
	Schema          string           `json:"schema"`
	Height          int64            `json:"height"`
	Baseline        int64            `json:"baseline"`
	Cap             int64            `json:"cap"`
	PolicyID        string           `json:"policy_id"`
	PolicyKey       string           `json:"policy_key"`
	ReplayDomain    string           `json:"replay_domain"`
	VerifierVersion string           `json:"verifier_version"`
	Proposer        string           `json:"proposer"`
	Validators      []ValidatorState `json:"validators"`
	AcceptedIDs     []string         `json:"accepted_ids"`
	Nullifiers      []string         `json:"nullifiers"`
}

type Application struct {
	abci.BaseApplication

	mu        sync.Mutex
	statePath string
	config    workpolicy.Config
	state     State
	staged    *State
}

func NewApplication(stateDirectory string, config workpolicy.Config) (*Application, error) {
	publicKey, err := config.PublicKey()
	if err != nil {
		return nil, err
	}
	if err := os.MkdirAll(stateDirectory, 0o755); err != nil {
		return nil, err
	}
	application := &Application{
		statePath: filepath.Join(stateDirectory, "accuchain-app-state.json"),
		config:    config,
		state: State{
			Schema:          StateSchema,
			Baseline:        Baseline,
			Cap:             WorkCap,
			PolicyID:        config.PolicyID,
			PolicyKey:       strings.ToUpper(hex.EncodeToString(publicKey)),
			ReplayDomain:    config.ReplayDomain,
			VerifierVersion: config.VerifierVersion,
			Validators:      []ValidatorState{},
			AcceptedIDs:     []string{},
			Nullifiers:      []string{},
		},
	}
	if raw, err := os.ReadFile(application.statePath); err == nil {
		if err := strictDecode(raw, &application.state); err != nil {
			return nil, fmt.Errorf("load application state: %w", err)
		}
		if err := validateState(application.state, config); err != nil {
			return nil, fmt.Errorf("validate application state: %w", err)
		}
	} else if !errors.Is(err, os.ErrNotExist) {
		return nil, err
	}
	return application, nil
}

func (application *Application) Info(context.Context, *abci.RequestInfo) (*abci.ResponseInfo, error) {
	application.mu.Lock()
	defer application.mu.Unlock()
	raw, digest, err := marshalState(application.state)
	if err != nil {
		return nil, err
	}
	return &abci.ResponseInfo{
		Data:             fmt.Sprintf("{\"height\":%d,\"validators\":%d,\"state_bytes\":%d}", application.state.Height, len(application.state.Validators), len(raw)),
		Version:          version.ABCIVersion,
		AppVersion:       AppVersion,
		LastBlockHeight:  application.state.Height,
		LastBlockAppHash: digest,
	}, nil
}

func (application *Application) InitChain(_ context.Context, request *abci.RequestInitChain) (*abci.ResponseInitChain, error) {
	application.mu.Lock()
	defer application.mu.Unlock()
	if application.state.Height != 0 || len(application.state.Validators) > 0 {
		_, digest, err := marshalState(application.state)
		return &abci.ResponseInitChain{AppHash: digest}, err
	}
	if len(request.Validators) == 0 {
		return nil, errors.New("InitChain requires at least one validator")
	}
	for _, validator := range request.Validators {
		publicKey, err := cryptoencoding.PubKeyFromProto(validator.PubKey)
		if err != nil {
			return nil, err
		}
		application.state.Validators = append(application.state.Validators, ValidatorState{
			Address: strings.ToUpper(hex.EncodeToString(publicKey.Address())),
			Weight:  Baseline,
		})
	}
	sort.Slice(application.state.Validators, func(i, j int) bool {
		return application.state.Validators[i].Address < application.state.Validators[j].Address
	})
	if err := validateState(application.state, application.config); err != nil {
		return nil, err
	}
	_, digest, err := marshalState(application.state)
	return &abci.ResponseInitChain{AppHash: digest}, err
}

func (application *Application) CheckTx(_ context.Context, request *abci.RequestCheckTx) (*abci.ResponseCheckTx, error) {
	application.mu.Lock()
	defer application.mu.Unlock()
	state := cloneState(application.state)
	if err := application.applyClaim(&state, request.Tx, max(state.Height+1, 1)); err != nil {
		return &abci.ResponseCheckTx{Code: invalidTxCode, Log: err.Error()}, nil
	}
	return &abci.ResponseCheckTx{Code: abci.CodeTypeOK, GasWanted: 1}, nil
}

func (application *Application) PrepareProposal(_ context.Context, request *abci.RequestPrepareProposal) (*abci.ResponsePrepareProposal, error) {
	application.mu.Lock()
	defer application.mu.Unlock()
	state := cloneState(application.state)
	selected := make([][]byte, 0, len(request.Txs))
	totalBytes := int64(0)
	for _, transaction := range request.Txs {
		if request.MaxTxBytes >= 0 && totalBytes+int64(len(transaction)) > request.MaxTxBytes {
			continue
		}
		if err := application.applyClaim(&state, transaction, request.Height); err == nil {
			selected = append(selected, transaction)
			totalBytes += int64(len(transaction))
		}
	}
	for {
		_, _, digest, err := application.computePostState(selected, request.Height)
		if err != nil {
			return nil, err
		}
		commitment, err := marshalProposalCommitment(request.Height, digest)
		if err != nil {
			return nil, err
		}
		if request.MaxTxBytes < 0 || totalBytes+int64(len(commitment)) <= request.MaxTxBytes {
			proposal := make([][]byte, 0, len(selected)+1)
			proposal = append(proposal, selected...)
			proposal = append(proposal, commitment)
			return &abci.ResponsePrepareProposal{Txs: proposal}, nil
		}
		if len(selected) == 0 {
			return nil, errors.New("proposal byte limit cannot fit scheduler post-state commitment")
		}
		last := len(selected) - 1
		totalBytes -= int64(len(selected[last]))
		selected = selected[:last]
	}
}

func (application *Application) ProcessProposal(_ context.Context, request *abci.RequestProcessProposal) (*abci.ResponseProcessProposal, error) {
	application.mu.Lock()
	defer application.mu.Unlock()
	if _, _, _, err := application.verifyProposal(request.Txs, request.Height); err != nil {
		return &abci.ResponseProcessProposal{Status: abci.ResponseProcessProposal_REJECT}, nil
	}
	return &abci.ResponseProcessProposal{Status: abci.ResponseProcessProposal_ACCEPT}, nil
}

func (application *Application) FinalizeBlock(_ context.Context, request *abci.RequestFinalizeBlock) (*abci.ResponseFinalizeBlock, error) {
	application.mu.Lock()
	defer application.mu.Unlock()
	state, raw, digest, err := application.verifyProposal(request.Txs, request.Height)
	if err != nil {
		return nil, fmt.Errorf("FinalizeBlock received proposal not accepted by ProcessProposal: %w", err)
	}
	results := make([]*abci.ExecTxResult, len(request.Txs))
	for index := range request.Txs {
		results[index] = &abci.ExecTxResult{Code: abci.CodeTypeOK}
	}
	application.staged = &state
	return &abci.ResponseFinalizeBlock{
		TxResults: results,
		AppHash:   digest,
		Events: []abci.Event{{
			Type: SchedulerEventType,
			Attributes: []abci.EventAttribute{{
				Key:   SchedulerStateKey,
				Value: base64.StdEncoding.EncodeToString(raw),
			}},
		}},
	}, nil
}

func (application *Application) computePostState(transactions [][]byte, height int64) (State, []byte, []byte, error) {
	state := cloneState(application.state)
	state.Height = height
	for _, transaction := range transactions {
		if err := application.applyClaim(&state, transaction, height); err != nil {
			return State{}, nil, nil, err
		}
	}
	selectNextProposer(&state)
	if err := validateState(state, application.config); err != nil {
		return State{}, nil, nil, fmt.Errorf("post-state invariant: %w", err)
	}
	raw, digest, err := marshalState(state)
	return state, raw, digest, err
}

func (application *Application) verifyProposal(transactions [][]byte, height int64) (State, []byte, []byte, error) {
	if len(transactions) == 0 {
		return State{}, nil, nil, errors.New("proposal is missing scheduler post-state commitment")
	}
	claims := transactions[:len(transactions)-1]
	commitmentRaw := transactions[len(transactions)-1]
	for _, transaction := range claims {
		if isProposalCommitment(transaction) {
			return State{}, nil, nil, errors.New("scheduler post-state commitment must appear exactly once and last")
		}
	}
	state, raw, digest, err := application.computePostState(claims, height)
	if err != nil {
		return State{}, nil, nil, err
	}
	expected, err := marshalProposalCommitment(height, digest)
	if err != nil {
		return State{}, nil, nil, err
	}
	if !bytes.Equal(commitmentRaw, expected) {
		return State{}, nil, nil, errors.New("scheduler post-state commitment does not match recomputed application state")
	}
	return state, raw, digest, nil
}

func marshalProposalCommitment(height int64, digest []byte) ([]byte, error) {
	if height <= 0 || len(digest) != sha256.Size {
		return nil, errors.New("invalid scheduler proposal commitment context")
	}
	return json.Marshal(ProposalCommitment{
		Schema:  ProposalCommitmentSchema,
		Height:  height,
		AppHash: strings.ToUpper(hex.EncodeToString(digest)),
	})
}

func isProposalCommitment(raw []byte) bool {
	var envelope struct {
		Schema string `json:"schema"`
	}
	return json.Unmarshal(raw, &envelope) == nil && envelope.Schema == ProposalCommitmentSchema
}

func (application *Application) Commit(context.Context, *abci.RequestCommit) (*abci.ResponseCommit, error) {
	application.mu.Lock()
	defer application.mu.Unlock()
	if application.staged == nil {
		return nil, errors.New("Commit called without staged FinalizeBlock state")
	}
	raw, _, err := marshalState(*application.staged)
	if err != nil {
		return nil, err
	}
	temporary := application.statePath + ".tmp"
	if err := os.WriteFile(temporary, append(raw, '\n'), 0o600); err != nil {
		return nil, err
	}
	if err := os.Rename(temporary, application.statePath); err != nil {
		return nil, err
	}
	application.state = cloneState(*application.staged)
	application.staged = nil
	return &abci.ResponseCommit{}, nil
}

func (application *Application) Query(context.Context, *abci.RequestQuery) (*abci.ResponseQuery, error) {
	application.mu.Lock()
	defer application.mu.Unlock()
	raw, _, err := marshalState(application.state)
	if err != nil {
		return nil, err
	}
	return &abci.ResponseQuery{Code: abci.CodeTypeOK, Value: raw, Height: application.state.Height}, nil
}

func (application *Application) applyClaim(state *State, raw []byte, height int64) error {
	claim, err := workpolicy.DecodeClaim(raw)
	if err != nil {
		return fmt.Errorf("decode work claim: %w", err)
	}
	if err := workpolicy.VerifyClaim(application.config, claim, height); err != nil {
		return err
	}
	validatorIndex := -1
	for index := range state.Validators {
		if state.Validators[index].Address == claim.Subject {
			validatorIndex = index
			break
		}
	}
	if validatorIndex < 0 {
		return errors.New("work subject is not an active validator")
	}
	exactID, err := workpolicy.ExactID(claim)
	if err != nil {
		return err
	}
	nullifier := workpolicy.Nullifier(application.config, claim.Commitment)
	if containsSorted(state.AcceptedIDs, exactID) {
		return errors.New("exact work ID already accepted")
	}
	if containsSorted(state.Nullifiers, nullifier) {
		return errors.New("semantic work nullifier already consumed")
	}
	state.AcceptedIDs = insertSorted(state.AcceptedIDs, exactID)
	state.Nullifiers = insertSorted(state.Nullifiers, nullifier)
	state.Validators[validatorIndex].Work += claim.Amount
	state.Validators[validatorIndex].Weight = Baseline + min(state.Validators[validatorIndex].Work, WorkCap)
	return nil
}

func selectNextProposer(state *State) {
	totalWeight := int64(0)
	selected := 0
	for index := range state.Validators {
		state.Validators[index].Weight = Baseline + min(state.Validators[index].Work, WorkCap)
		totalWeight += state.Validators[index].Weight
		state.Validators[index].Priority += state.Validators[index].Weight
		if state.Validators[index].Priority > state.Validators[selected].Priority ||
			(state.Validators[index].Priority == state.Validators[selected].Priority && state.Validators[index].Address < state.Validators[selected].Address) {
			selected = index
		}
	}
	state.Validators[selected].Priority -= totalWeight
	state.Proposer = state.Validators[selected].Address
}

func cloneState(state State) State {
	copyState := state
	copyState.Validators = make([]ValidatorState, len(state.Validators))
	copy(copyState.Validators, state.Validators)
	copyState.AcceptedIDs = make([]string, len(state.AcceptedIDs))
	copy(copyState.AcceptedIDs, state.AcceptedIDs)
	copyState.Nullifiers = make([]string, len(state.Nullifiers))
	copy(copyState.Nullifiers, state.Nullifiers)
	return copyState
}

func marshalState(state State) ([]byte, []byte, error) {
	raw, err := json.Marshal(state)
	if err != nil {
		return nil, nil, err
	}
	digest := sha256.Sum256(raw)
	return raw, digest[:], nil
}

func strictDecode(raw []byte, target any) error {
	decoder := json.NewDecoder(bytes.NewReader(raw))
	decoder.DisallowUnknownFields()
	if err := decoder.Decode(target); err != nil {
		return err
	}
	var trailing any
	if err := decoder.Decode(&trailing); err == io.EOF {
		return nil
	} else if err == nil {
		return errors.New("multiple JSON values")
	} else {
		return err
	}
}

func containsSorted(values []string, target string) bool {
	index := sort.SearchStrings(values, target)
	return index < len(values) && values[index] == target
}

func insertSorted(values []string, target string) []string {
	index := sort.SearchStrings(values, target)
	values = append(values, "")
	copy(values[index+1:], values[index:])
	values[index] = target
	return values
}

func validateState(state State, config workpolicy.Config) error {
	publicKey, err := config.PublicKey()
	if err != nil {
		return err
	}
	if state.Schema != StateSchema || state.Height < 0 || state.Baseline != Baseline || state.Cap != WorkCap {
		return errors.New("state schema, height, baseline, or cap is invalid")
	}
	if state.PolicyID != config.PolicyID || state.ReplayDomain != config.ReplayDomain || state.VerifierVersion != config.VerifierVersion ||
		state.PolicyKey != strings.ToUpper(hex.EncodeToString(publicKey)) {
		return errors.New("state policy context does not match configuration")
	}
	previousAddress := ""
	proposerFound := false
	for index, validator := range state.Validators {
		if !canonicalHex(validator.Address, 20) || (index > 0 && previousAddress >= validator.Address) {
			return errors.New("state validator addresses are malformed or unsorted")
		}
		if validator.Work < 0 || validator.Weight != Baseline+min(validator.Work, WorkCap) {
			return errors.New("state validator work and weight are inconsistent")
		}
		if validator.Address == state.Proposer {
			proposerFound = true
		}
		previousAddress = validator.Address
	}
	if state.Height > 0 && (!proposerFound || len(state.Validators) == 0) {
		return errors.New("state proposer is not an active validator")
	}
	if err := validateSortedDigests("accepted ID", state.AcceptedIDs); err != nil {
		return err
	}
	return validateSortedDigests("nullifier", state.Nullifiers)
}

func validateSortedDigests(label string, values []string) error {
	previous := ""
	for index, value := range values {
		if !canonicalHex(value, sha256.Size) || (index > 0 && previous >= value) {
			return fmt.Errorf("state %s list is malformed or unsorted", label)
		}
		previous = value
	}
	return nil
}

func canonicalHex(value string, byteLength int) bool {
	if value != strings.ToUpper(value) || len(value) != byteLength*2 {
		return false
	}
	decoded, err := hex.DecodeString(value)
	return err == nil && len(decoded) == byteLength
}
