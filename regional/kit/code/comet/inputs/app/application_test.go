package app

import (
	"context"
	"crypto/ed25519"
	cryptorand "crypto/rand"
	"encoding/hex"
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"testing"

	abci "github.com/cometbft/cometbft/abci/types"
	ced25519 "github.com/cometbft/cometbft/crypto/ed25519"
	cryptoencoding "github.com/cometbft/cometbft/crypto/encoding"

	"accuchain/tdsc/cometbft/workpolicy"
)

func TestApplicationCommitsWorkWeightedProposerWithoutValidatorUpdates(t *testing.T) {
	t.Parallel()
	ctx := context.Background()
	publicKey, privateKey, err := ed25519.GenerateKey(cryptorand.Reader)
	if err != nil {
		t.Fatal(err)
	}
	config := workpolicy.NewConfig(publicKey)
	stateDirectory := t.TempDir()
	application, err := NewApplication(stateDirectory, config)
	if err != nil {
		t.Fatal(err)
	}
	validatorA := ced25519.GenPrivKey().PubKey()
	validatorB := ced25519.GenPrivKey().PubKey()
	protoA, _ := cryptoencoding.PubKeyToProto(validatorA)
	protoB, _ := cryptoencoding.PubKeyToProto(validatorB)
	_, err = application.InitChain(ctx, &abci.RequestInitChain{Validators: []abci.ValidatorUpdate{
		{PubKey: protoA, Power: 10},
		{PubKey: protoB, Power: 10},
	}})
	if err != nil {
		t.Fatal(err)
	}
	subject := strings.ToUpper(hex.EncodeToString(validatorA.Address()))
	artifactPath := filepath.Join(t.TempDir(), "release.txt")
	if err := os.WriteFile(artifactPath, []byte("0123456789abcdef0123456789abcdef"), 0o600); err != nil {
		t.Fatal(err)
	}
	task, err := workpolicy.BuildTask(artifactPath, "release-integrity", 2)
	if err != nil {
		t.Fatal(err)
	}
	claim, err := workpolicy.IssueClaim(config, privateKey, task, subject, "envelope-a", 1, 10)
	if err != nil {
		t.Fatal(err)
	}
	tx, _ := json.Marshal(claim)
	check, err := application.CheckTx(ctx, &abci.RequestCheckTx{Tx: tx})
	if err != nil || check.Code != abci.CodeTypeOK {
		t.Fatalf("CheckTx failed: response=%+v err=%v", check, err)
	}
	prepared, err := application.PrepareProposal(ctx, &abci.RequestPrepareProposal{Height: 1, MaxTxBytes: 1 << 20, Txs: [][]byte{tx}})
	if err != nil {
		t.Fatal(err)
	}
	if len(prepared.Txs) != 2 || !isProposalCommitment(prepared.Txs[1]) {
		t.Fatalf("proposal does not end in one scheduler commitment: %q", prepared.Txs)
	}
	processed, err := application.ProcessProposal(ctx, &abci.RequestProcessProposal{Height: 1, Txs: prepared.Txs})
	if err != nil || processed.Status != abci.ResponseProcessProposal_ACCEPT {
		t.Fatalf("ProcessProposal failed: response=%+v err=%v", processed, err)
	}
	finalized, err := application.FinalizeBlock(ctx, &abci.RequestFinalizeBlock{Height: 1, Txs: prepared.Txs})
	if err != nil {
		t.Fatal(err)
	}
	var commitment ProposalCommitment
	if err := strictDecode(prepared.Txs[1], &commitment); err != nil {
		t.Fatal(err)
	}
	if commitment.AppHash != strings.ToUpper(hex.EncodeToString(finalized.AppHash)) {
		t.Fatalf("proposal commitment %s does not match FinalizeBlock AppHash %X", commitment.AppHash, finalized.AppHash)
	}
	if len(finalized.ValidatorUpdates) != 0 {
		t.Fatalf("application changed native validator voting power: %+v", finalized.ValidatorUpdates)
	}
	if len(finalized.Events) != 1 || finalized.Events[0].Type != SchedulerEventType {
		t.Fatalf("missing committed scheduler event: %+v", finalized.Events)
	}
	if _, err := application.Commit(ctx, &abci.RequestCommit{}); err != nil {
		t.Fatal(err)
	}
	query, err := application.Query(ctx, &abci.RequestQuery{})
	if err != nil {
		t.Fatal(err)
	}
	var state State
	if err := json.Unmarshal(query.Value, &state); err != nil {
		t.Fatal(err)
	}
	if state.Proposer != subject {
		t.Fatalf("proposer = %s, want work subject %s", state.Proposer, subject)
	}
	var subjectState ValidatorState
	for _, validator := range state.Validators {
		if validator.Address == subject {
			subjectState = validator
		}
	}
	if subjectState.Work != workpolicy.MaxAmount || subjectState.Weight != Baseline+workpolicy.MaxAmount {
		t.Fatalf("unexpected work state: %+v", subjectState)
	}
	replay, _ := application.CheckTx(ctx, &abci.RequestCheckTx{Tx: tx})
	if replay.Code == abci.CodeTypeOK || !strings.Contains(replay.Log, "already accepted") {
		t.Fatalf("exact replay not rejected: %+v", replay)
	}
	claim2, err := workpolicy.IssueClaim(config, privateKey, task, subject, "envelope-b", 2, 10)
	if err != nil {
		t.Fatal(err)
	}
	tx2, _ := json.Marshal(claim2)
	semanticReplay, _ := application.CheckTx(ctx, &abci.RequestCheckTx{Tx: tx2})
	if semanticReplay.Code == abci.CodeTypeOK || !strings.Contains(semanticReplay.Log, "nullifier") {
		t.Fatalf("semantic replay not rejected: %+v", semanticReplay)
	}
	reloaded, err := NewApplication(stateDirectory, config)
	if err != nil {
		t.Fatal(err)
	}
	info, err := reloaded.Info(ctx, &abci.RequestInfo{})
	if err != nil || info.LastBlockHeight != 1 {
		t.Fatalf("state did not persist: info=%+v err=%v", info, err)
	}
}

func TestProcessProposalRejectsMissingOrMutatedSchedulerCommitment(t *testing.T) {
	t.Parallel()
	ctx := context.Background()
	publicKey, privateKey, err := ed25519.GenerateKey(cryptorand.Reader)
	if err != nil {
		t.Fatal(err)
	}
	config := workpolicy.NewConfig(publicKey)
	application, err := NewApplication(t.TempDir(), config)
	if err != nil {
		t.Fatal(err)
	}
	validator := ced25519.GenPrivKey().PubKey()
	proto, _ := cryptoencoding.PubKeyToProto(validator)
	if _, err := application.InitChain(ctx, &abci.RequestInitChain{Validators: []abci.ValidatorUpdate{{PubKey: proto, Power: 1}}}); err != nil {
		t.Fatal(err)
	}
	artifactPath := filepath.Join(t.TempDir(), "release.txt")
	if err := os.WriteFile(artifactPath, []byte("proposal commitment fixture"), 0o600); err != nil {
		t.Fatal(err)
	}
	task, err := workpolicy.BuildTask(artifactPath, "proposal-commitment", 8)
	if err != nil {
		t.Fatal(err)
	}
	claim, err := workpolicy.IssueClaim(
		config,
		privateKey,
		task,
		strings.ToUpper(hex.EncodeToString(validator.Address())),
		"envelope-a",
		1,
		10,
	)
	if err != nil {
		t.Fatal(err)
	}
	tx, _ := json.Marshal(claim)
	prepared, err := application.PrepareProposal(ctx, &abci.RequestPrepareProposal{Height: 1, MaxTxBytes: 1 << 20, Txs: [][]byte{tx}})
	if err != nil {
		t.Fatal(err)
	}

	mutatedClaim := claim
	mutatedClaim.Nonce = "tampered-after-prepare"
	mutatedClaimTx, _ := json.Marshal(mutatedClaim)
	tests := []struct {
		name string
		txs  [][]byte
	}{
		{name: "missing", txs: [][]byte{tx}},
		{name: "commitment not last", txs: [][]byte{prepared.Txs[1], tx}},
		{name: "claim changed after commitment", txs: [][]byte{mutatedClaimTx, prepared.Txs[1]}},
	}
	var decodedCommitment ProposalCommitment
	if err := strictDecode(prepared.Txs[1], &decodedCommitment); err != nil {
		t.Fatal(err)
	}
	if decodedCommitment.AppHash[0] == '0' {
		decodedCommitment.AppHash = "1" + decodedCommitment.AppHash[1:]
	} else {
		decodedCommitment.AppHash = "0" + decodedCommitment.AppHash[1:]
	}
	tamperedCommitment, _ := json.Marshal(decodedCommitment)
	tests = append(tests, struct {
		name string
		txs  [][]byte
	}{name: "mutated commitment", txs: [][]byte{tx, tamperedCommitment}})

	for _, test := range tests {
		t.Run(test.name, func(t *testing.T) {
			response, err := application.ProcessProposal(ctx, &abci.RequestProcessProposal{Height: 1, Txs: test.txs})
			if err != nil {
				t.Fatal(err)
			}
			if response.Status != abci.ResponseProcessProposal_REJECT {
				t.Fatalf("invalid proposal accepted: %+v", response)
			}
		})
	}
	if _, err := application.FinalizeBlock(ctx, &abci.RequestFinalizeBlock{Height: 1, Txs: [][]byte{tx}}); err == nil {
		t.Fatal("FinalizeBlock accepted a proposal without scheduler commitment")
	}
	check, err := application.CheckTx(ctx, &abci.RequestCheckTx{Tx: prepared.Txs[1]})
	if err != nil {
		t.Fatal(err)
	}
	if check.Code == abci.CodeTypeOK {
		t.Fatal("scheduler commitment was admitted through CheckTx")
	}
}

func TestInitChainRejectsEmptyValidatorSet(t *testing.T) {
	t.Parallel()
	publicKey, _, _ := ed25519.GenerateKey(cryptorand.Reader)
	application, err := NewApplication(t.TempDir(), workpolicy.NewConfig(publicKey))
	if err != nil {
		t.Fatal(err)
	}
	if _, err := application.InitChain(context.Background(), &abci.RequestInitChain{}); err == nil {
		t.Fatal("empty validator set accepted")
	}
}
