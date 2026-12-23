// Test-only overlay for the frozen consensus package. The two native
// proposals and all prevotes are real messages from one saved execution.
// The isolated predicate checks below do not sign any constructed variant.
package consensus

import (
	"bytes"
	"encoding/json"
	cstypes "github.com/cometbft/cometbft/consensus/types"
	"github.com/cometbft/cometbft/crypto/ed25519"
	"github.com/cometbft/cometbft/docket"
	cmtjson "github.com/cometbft/cometbft/libs/json"
	"github.com/cometbft/cometbft/libs/log"
	"github.com/cometbft/cometbft/types"
	"os"
	"testing"
)

func TestDocketSavedOrigin(t *testing.T) {
	raw, err := os.ReadFile(os.Getenv("ORIGIN_CASE"))
	if err != nil {
		t.Fatal(err)
	}
	var x struct {
		Genesis []struct {
			Address string
			Pub     struct{ Value []byte } `json:"pub_key"`
		}
		Rules     docket.Rules
		Block     json.RawMessage
		Envelopes []struct {
			Signer   string
			Proposal types.Proposal
		}
		Votes []types.Vote
	}
	if err = json.Unmarshal(raw, &x); err != nil {
		t.Fatal(err)
	}
	var b types.Block
	if err = cmtjson.Unmarshal(x.Block, &b); err != nil {
		t.Fatal(err)
	}
	if err = b.ValidateBasic(); err != nil {
		t.Fatal(err)
	}
	if len(x.Envelopes) != 2 || len(x.Genesis) != 4 || len(x.Votes) != 3 || b.Height != 5 || len(b.Txs) != 2 {
		t.Fatal("unexpected fixture dimensions")
	}
	keys := map[string]*types.Validator{}
	vals := []*types.Validator{}
	for _, k := range x.Genesis {
		v := types.NewValidator(ed25519.PubKey(k.Pub.Value), 1)
		if docket.Hex(v.Address) != k.Address {
			t.Fatal("address")
		}
		keys[k.Address] = v
		vals = append(vals, v)
	}
	fresh, relay := x.Envelopes[0], x.Envelopes[1]
	if fresh.Signer == relay.Signer || fresh.Proposal.Round != 0 || fresh.Proposal.POLRound != -1 ||
		relay.Proposal.Round != 2 || relay.Proposal.POLRound != 0 || !fresh.Proposal.BlockID.Equals(relay.Proposal.BlockID) {
		t.Fatal("wrong signed pair")
	}
	cs := &State{}
	cs.Logger = log.NewNopLogger()
	cs.state.ChainID = x.Rules.Chain
	cs.state.ConsensusParams.Block.MaxBytes = 22020096
	cs.Height = 5
	cs.Validators = types.NewValidatorSet(vals)
	cs.Votes = cstypes.NewHeightVoteSet(x.Rules.Chain, 5, cs.Validators)
	cs.Votes.SetRound(2)
	cs.rec = &recovery{}
	parts, err := b.MakePartSet(types.BlockPartSizeBytes)
	if err != nil {
		t.Fatal(err)
	}
	set := func(leader string, p types.Proposal) error {
		cs.Proposal = nil
		cs.Round = p.Round
		cs.Validators.Proposer = keys[leader].Copy()
		cs.rec.pick.Leader = leader
		cs.ProposalBlock = &b
		cs.ProposalBlockParts = parts
		return cs.defaultSetProposal(&p)
	}
	sub := func(name string, ok bool) {
		t.Run(name, func(t *testing.T) {
			if !ok {
				t.Fatal(name)
			}
		})
	}
	sub("different-proposer-rejected", set(relay.Signer, fresh.Proposal) != nil && cs.Proposal == nil)
	sub("original-fresh-admitted", set(fresh.Signer, fresh.Proposal) == nil && cs.isProposalComplete())
	// Evaluate freshness independently of the outer signature predicate. In
	// particular even selecting the original author again does not suffice.
	later := fresh.Proposal
	later.Round = 2
	cs.Round = 2
	cs.Proposal = &later
	sub("short-prefix-same-author-rejected", !cs.isProposalComplete())
	cs.rec.pick.Leader = relay.Signer
	sub("short-prefix-new-author-rejected", !cs.isProposalComplete())
	if err = set(relay.Signer, relay.Proposal); err != nil {
		t.Fatal(err)
	}
	sub("signed-relay-without-prevotes-rejected", !cs.isProposalComplete())
	for i := range x.Votes {
		vote := &x.Votes[i]
		if vote.Round != 0 || vote.Height != 5 || !vote.BlockID.Equals(fresh.Proposal.BlockID) {
			t.Fatal("wrong vote")
		}
		if ok, e := cs.Votes.AddVote(vote, "", false); e != nil || !ok {
			t.Fatal("vote not added", e)
		}
		if i == 1 {
			sub("signed-relay-below-quorum-rejected", !cs.isProposalComplete())
		}
	}
	sub("signed-relay-exact-quorum-admitted", cs.isProposalComplete())
	a := relay.Proposal
	a.POLRound = 1
	cs.Proposal = &a
	sub("wrong-proof-round-rejected", !cs.isProposalComplete())
	// Change the second transaction and bind the envelope locally to this
	// new ID. The old prevote set remains untouched. No signature is issued.
	txs := append([]types.Tx(nil), b.Txs...)
	txs[1] = append(append([]byte(nil), txs[1]...), ' ')
	other := types.MakeBlock(b.Height, txs, b.LastCommit, b.Evidence.Evidence)
	other.Header = b.Header
	other.DataHash = other.Data.Hash()
	different, e := other.MakePartSet(types.BlockPartSizeBytes)
	if e != nil {
		t.Fatal(e)
	}
	if bytes.Equal(b.Hash(), other.Hash()) {
		t.Fatal("value did not change")
	}
	a = relay.Proposal
	a.BlockID = types.BlockID{Hash: other.Hash(), PartSetHeader: different.Header()}
	cs.Proposal = &a
	cs.ProposalBlock = other
	cs.ProposalBlockParts = different
	sub("different-id-same-prefix-rejected", !cs.isProposalComplete())
}
