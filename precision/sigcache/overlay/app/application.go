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
	"github.com/cometbft/cometbft/docket"
	"os"
	"path/filepath"
	"sort"
	"strconv"
	"strings"
	"sync"

	abci "github.com/cometbft/cometbft/abci/types"
	cryptoencoding "github.com/cometbft/cometbft/crypto/encoding"
	"github.com/cometbft/cometbft/version"

	"accuchain/tdsc/cometbft/workpolicy"
)

const (
	StateSchema              = "docket-period-state-3-r16"
	ProposalCommitmentSchema = "accuchain-cometbft-proposal-commitment-1"
	SchedulerEventType       = "docket.period.v3"
	SchedulerStateKey        = "state_b64"
	Baseline                 = int64(1)
	WorkCap                  = int64(64)
	AppVersion               = uint64(3)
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
	Period          int64            `json:"period"`
	Mode            string           `json:"selection"`
	History         string           `json:"history"`
	Batch           string           `json:"batch"`
	Added           int64            `json:"added"`
	Total           int64            `json:"total"`
	Activity        [][3]string      `json:"activity,omitempty"`

	TimeoutEpoch string `json:"journal_epoch,omitempty"`
}

// Two lookup tables hold the committed prefix only. A candidate block
// gets a separate, disposable pair of maps. No mempool check spends a key.
type Pair [2]string
type Journal struct {
	Snapshot State
	Keys     []Pair
}
type Application struct {
	abci.BaseApplication
	sigs         *workpolicy.SignatureCache
	phase        workpolicy.Phase
	observe      bool
	mu           sync.Mutex
	statePath    string
	config       workpolicy.Config
	replacement  workpolicy.Config
	cutover      int64
	state        State
	exact, spent map[string]bool
	staged       *Journal
	verbose      bool
	full         []Pair
}

// ConfigureSignatureCache sets process-local performance options. Normal
// deployments leave telemetry off. No journal or app hash includes it.
func (a *Application) ConfigureSignatureCache(capacity int, record bool) {
	a.mu.Lock()
	defer a.mu.Unlock()
	a.sigs = workpolicy.NewSignatureCache(capacity, record)
	a.observe = record
}

func NewApplication(dir string, config workpolicy.Config) (*Application, error) {
	return NewWithCutover(dir, config, 0, workpolicy.Config{})
}

// NewWithCutover fixes one issuer replacement before genesis. No operator
// input can alter this rule mid-run. This is the application-level
// revocation experiment, not dynamic governance or key discovery.
func NewWithCutover(dir string, config workpolicy.Config, height int64, replacement workpolicy.Config) (*Application, error) {
	key, e := config.PublicKey()
	if e != nil {
		return nil, e
	}
	if e = os.MkdirAll(dir, 0700); e != nil {
		return nil, e
	}
	a := &Application{statePath: filepath.Join(dir, "head.json"), config: config, exact: map[string]bool{}, spent: map[string]bool{}, verbose: os.Getenv("DOCKET_EVENT_HISTORY") == "1"}
	a.state = State{Schema: StateSchema, Baseline: 1, Cap: 3, Period: 20, Mode: "stock", PolicyID: config.PolicyID,
		PolicyKey: docket.Hex(key), ReplayDomain: config.ReplayDomain, VerifierVersion: config.VerifierVersion, Validators: []ValidatorState{},
		History: docket.ID("empty", config), Batch: docket.ID("batch", []Pair{})}
	if height != 0 {
		peer := replacement
		pk, err := replacement.PublicKey()
		peer.PublicKeyBase64 = config.PublicKeyBase64
		if height < 2 || err != nil || peer != config || bytes.Equal(key, pk) {
			return nil, errors.New("invalid prearranged cutover")
		}
		a.replacement = replacement
		a.cutover = height
		a.state.History = docket.ID("empty-rotation", []any{config, height, replacement})
	}
	if r := docket.Active(); r != nil {
		a.state.TimeoutEpoch = r.Epoch()
		a.state.Period = r.Period
		a.state.Mode = r.Mode
		a.state.Cap = r.Budget
	}
	if raw, err := os.ReadFile(a.statePath); err == nil {
		var latest State
		if e = docket.Canonical(raw, &latest); e != nil {
			return nil, e
		}
		if e = a.validate(latest); e != nil {
			return nil, e
		}
		for i := int64(1); i <= latest.Height; i++ {
			x, err := os.ReadFile(a.jfile(i))
			if err != nil {
				return nil, err
			}
			var v Journal
			if err = docket.Canonical(x, &v); err != nil {
				return nil, err
			}
			z := v.Snapshot
			if err = a.validate(z); err != nil {
				return nil, err
			}
			if z.Height != i || z.Total != a.state.Total+int64(len(v.Keys)) || z.Added != int64(len(v.Keys)) || v.Keys == nil ||
				z.Batch != docket.ID("batch", v.Keys) || z.History != history(a.state.History, i, z.Batch) {
				return nil, errors.New("inconsistent spent-key log")
			}
			for _, p := range v.Keys {
				if !docket.ValidHex(p[0], 32) || !docket.ValidHex(p[1], 32) || a.exact[p[0]] || a.spent[p[1]] {
					return nil, errors.New("duplicate or malformed record")
				}
				a.exact[p[0]] = true
				a.spent[p[1]] = true
			}
			if a.verbose {
				a.full = append(a.full, v.Keys...)
			}
			a.state = z
		}
		if !bytes.Equal(docket.Encode(a.state), raw) {
			return nil, errors.New("mismatched history head")
		}
	} else if !errors.Is(err, os.ErrNotExist) {
		return nil, err
	}
	// Only one uncommitted successor is possible for this writer.
	entries, e := os.ReadDir(dir)
	if e != nil {
		return nil, e
	}
	for _, v := range entries {
		if !strings.HasPrefix(v.Name(), "batch-") {
			continue
		}
		x, err := strconv.ParseInt(strings.TrimSuffix(strings.TrimPrefix(v.Name(), "batch-"), ".json"), 10, 64)
		if err != nil || x < 1 || x-1 > a.state.Height || filepath.Base(a.jfile(x)) != v.Name() || !v.Type().IsRegular() {
			return nil, errors.New("invalid or missing journal head")
		}
	}
	return a, nil
}
func history(prev string, h int64, batch string) string {
	return docket.ID("journal", []string{prev, strconv.FormatInt(h, 10), batch})
}
func (a *Application) jfile(h int64) string {
	return filepath.Join(filepath.Dir(a.statePath), fmt.Sprintf("batch-%012d.json", h))
}
func (a *Application) validate(s State) error {
	b := a.state
	if s.Schema != StateSchema || s.Height < 0 || s.Baseline != 1 || s.Cap != b.Cap || s.Period != b.Period || s.Mode != b.Mode || s.PolicyID != b.PolicyID || s.PolicyKey != b.PolicyKey || s.TimeoutEpoch != b.TimeoutEpoch || s.ReplayDomain != b.ReplayDomain || s.VerifierVersion != b.VerifierVersion || !docket.ValidHex(s.Batch, 32) || !docket.ValidHex(s.History, 32) || s.Added < 0 || s.Total < s.Added {
		return errors.New("bad scheduler domain")
	}
	r := docket.Active()
	if len(s.Validators) < 4 || len(s.Validators) > 16 || r != nil && len(s.Validators) != len(r.Members) {
		return errors.New("wrong validator count")
	}
	bonus := int64(0)
	ok := false
	var z int64
	for i, v := range s.Validators {
		if !docket.ValidHex(v.Address, 20) || i > 0 && v.Address <= s.Validators[i-1].Address || r != nil && v.Address != r.Members[i].Address || v.Weight < docket.Resolution || v.Weight > docket.MaxWeight || v.Work < 0 || v.Priority < -(1<<56) || v.Priority > 1<<56 {
			return errors.New("inconsistent validator")
		}
		if v.Address == s.Proposer {
			ok = true
		}
		bonus += v.Weight - docket.Resolution
		z += v.Priority
		if s.Height%s.Period == 0 && (s.Mode == "work" || s.Mode == "stock" || s.Mode == "flat") && (v.Work != 0 || v.Priority != 0) {
			return errors.New("missing reset")
		}
	}
	if !ok || z != 0 || len(s.Activity) > 8 || (s.Mode == "work" || s.Mode == "stock") && bonus > s.Cap*docket.Resolution || s.Mode == "flat" && bonus != 0 {
		return errors.New("invalid projection")
	}
	return nil
}
func (a *Application) Info(context.Context, *abci.RequestInfo) (*abci.ResponseInfo, error) {
	a.mu.Lock()
	defer a.mu.Unlock()
	_, d, e := marshalState(a.state)
	return &abci.ResponseInfo{Data: fmt.Sprint(a.state.Height), Version: version.ABCIVersion, AppVersion: AppVersion, LastBlockHeight: a.state.Height, LastBlockAppHash: d}, e
}
func (a *Application) InitChain(_ context.Context, r *abci.RequestInitChain) (*abci.ResponseInitChain, error) {
	a.mu.Lock()
	defer a.mu.Unlock()
	if c := docket.Active(); c != nil && c.Chain != r.ChainId {
		return nil, errors.New("chain mismatch")
	}
	if len(a.state.Validators) == 0 {
		for _, v := range r.Validators {
			pub, e := cryptoencoding.PubKeyFromProto(v.PubKey)
			if e != nil {
				return nil, e
			}
			if v.Power != 1 {
				return nil, errors.New("unit voting power required by benchmark")
			}
			a.state.Validators = append(a.state.Validators, ValidatorState{Address: docket.Hex(pub.Address()), Weight: docket.Resolution})
		}
		vs := a.state.Validators
		sort.Slice(vs, func(i, j int) bool { return vs[i].Address < vs[j].Address })
		if len(vs) == 0 {
			return nil, errors.New("empty epoch")
		}
		a.state.Proposer = vs[0].Address
	}
	if e := a.validate(a.state); e != nil {
		return nil, e
	}
	_, d, e := marshalState(a.state)
	return &abci.ResponseInitChain{AppHash: d}, e
}
func (a *Application) CheckTx(_ context.Context, r *abci.RequestCheckTx) (*abci.ResponseCheckTx, error) {
	a.mu.Lock()
	defer a.mu.Unlock()
	a.phase = workpolicy.Check
	_, _, _, e := a.admit(r.Tx, a.state.Height+1)
	if e != nil {
		return &abci.ResponseCheckTx{Code: invalidTxCode, Log: e.Error()}, nil
	}
	return &abci.ResponseCheckTx{GasWanted: 1}, nil
}
func (a *Application) admit(raw []byte, h int64) (Pair, int, int64, error) {
	var p Pair
	t, e := workpolicy.DecodeClaim(raw)
	if e != nil {
		return p, 0, 0, e
	}
	verifier := a.config
	if a.cutover > 0 && h >= a.cutover {
		verifier = a.replacement
	}
	if e = workpolicy.VerifyWithCache(verifier, t, h, a.sigs, a.phase); e != nil {
		return p, 0, 0, e
	}
	idx := -1
	for i, v := range a.state.Validators {
		if v.Address == t.Subject {
			idx = i
		}
	}
	if idx < 0 || t.Amount < 1 || t.Amount > 16 {
		return p, 0, 0, errors.New("invalid subject or amount")
	}
	p[0], e = workpolicy.ExactID(t)
	if e != nil {
		return p, 0, 0, e
	}
	p[1] = workpolicy.Nullifier(a.config, t.Commitment)
	if a.exact[p[0]] || a.spent[p[1]] {
		return p, 0, 0, errors.New("spent claim or job")
	}
	return p, idx, t.Amount, nil
}
func (a *Application) Commit(context.Context, *abci.RequestCommit) (*abci.ResponseCommit, error) {
	a.mu.Lock()
	defer a.mu.Unlock()
	v := a.staged
	if v == nil || v.Snapshot.Height != a.state.Height+1 {
		return nil, errors.New("no successor staged")
	}
	// Sync the checked delta before publishing the new head. A delta beyond
	// the head is not committed and can be regenerated by native block replay.
	if e := docket.Atomic(a.jfile(v.Snapshot.Height), docket.Encode(v)); e != nil {
		return nil, e
	}
	if e := docket.Atomic(a.statePath, docket.Encode(v.Snapshot)); e != nil {
		return nil, e
	}
	for _, p := range v.Keys {
		a.exact[p[0]] = true
		a.spent[p[1]] = true
	}
	if a.verbose {
		a.full = append(a.full, v.Keys...)
	}
	a.state = v.Snapshot
	if a.observe {
		fmt.Printf("DOCKET_SIGNATURES %d %s\n", a.state.Height, docket.Encode(a.sigs.Snapshot()))
	}
	a.staged = nil
	return &abci.ResponseCommit{}, nil
}
func (a *Application) Query(context.Context, *abci.RequestQuery) (*abci.ResponseQuery, error) {
	a.mu.Lock()
	defer a.mu.Unlock()
	return &abci.ResponseQuery{Value: docket.Encode(a.state), Height: a.state.Height}, nil
}
func (a *Application) PrepareProposal(_ context.Context, r *abci.RequestPrepareProposal) (*abci.ResponsePrepareProposal, error) {
	a.mu.Lock()
	defer a.mu.Unlock()
	a.phase = workpolicy.Prepare
	var voters []string
	for _, v := range r.LocalLastCommit.Votes {
		if v.BlockIdFlag == 2 {
			voters = append(voters, docket.Hex(v.Validator.Address))
		}
	}
	_, txs, _, e := a.process(r.Txs, r.Height, r.ProposerAddress, voters, true, r.MaxTxBytes)
	if e != nil {
		return nil, e
	}
	return &abci.ResponsePrepareProposal{Txs: txs}, nil
}
func votes(c abci.CommitInfo) []string {
	var y []string
	for _, v := range c.Votes {
		if v.BlockIdFlag == 2 {
			y = append(y, docket.Hex(v.Validator.Address))
		}
	}
	return y
}
func (a *Application) ProcessProposal(_ context.Context, r *abci.RequestProcessProposal) (*abci.ResponseProcessProposal, error) {
	a.mu.Lock()
	defer a.mu.Unlock()
	a.phase = workpolicy.Process
	_, _, _, e := a.process(r.Txs, r.Height, r.ProposerAddress, votes(r.ProposedLastCommit), false, -1)
	if e != nil {
		return &abci.ResponseProcessProposal{Status: abci.ResponseProcessProposal_REJECT}, nil
	}
	return &abci.ResponseProcessProposal{Status: abci.ResponseProcessProposal_ACCEPT}, nil
}
func (a *Application) FinalizeBlock(_ context.Context, r *abci.RequestFinalizeBlock) (*abci.ResponseFinalizeBlock, error) {
	a.mu.Lock()
	defer a.mu.Unlock()
	a.phase = workpolicy.Final
	a.staged = nil
	v, _, d, e := a.process(r.Txs, r.Height, r.ProposerAddress, votes(r.DecidedLastCommit), false, -1)
	if e != nil {
		return nil, e
	}
	a.staged = v
	events := []abci.Event{{Type: SchedulerEventType, Attributes: []abci.EventAttribute{{Key: SchedulerStateKey, Value: base64.StdEncoding.EncodeToString(docket.Encode(v.Snapshot))}}}}
	if a.verbose {
		// Event-only ablation. All other state and admission logic are identical.
		all := append(append([]Pair{}, a.full...), v.Keys...)
		events = append(events, abci.Event{Type: "docket.history.diagnostic", Attributes: []abci.EventAttribute{{Key: "pairs", Value: base64.StdEncoding.EncodeToString(docket.Encode(all))}}})
	}
	return &abci.ResponseFinalizeBlock{TxResults: makeResults(len(r.Txs)), AppHash: d, Events: events}, nil
}
func makeResults(n int) []*abci.ExecTxResult {
	x := make([]*abci.ExecTxResult, n)
	for i := range x {
		x[i] = &abci.ExecTxResult{Code: abci.CodeTypeOK}
	}
	return x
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

func marshalState(state State) ([]byte, []byte, error) {
	raw, err := json.Marshal(state)
	if err != nil {
		return nil, nil, err
	}
	digest := sha256.Sum256(raw)
	return raw, digest[:], nil
}
