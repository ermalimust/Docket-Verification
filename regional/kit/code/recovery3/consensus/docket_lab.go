package consensus

// Optional test-only scheduling of the delivery of genuine peer messages.
// No vote is manufactured or changed. Hold before WAL admission and
// drain on the next local round, in the order received.
import (
	"fmt"
	"github.com/cometbft/cometbft/docket"
	cmtproto "github.com/cometbft/cometbft/proto/tendermint/types"
)

type delayedPeer struct {
	Msg    msgInfo
	Height int64
	Round  int32
}

func (cs *State) docketDefer(mi msgInfo) bool {
	if cs.rec == nil || !docket.LabEnabled() {
		return false
	}
	var h int64
	var r int32
	var label string
	switch x := mi.Msg.(type) {
	case *ProposalMessage:
		h = x.Proposal.Height
		r = x.Proposal.Round
		label = "defer-proposal"
	case *BlockPartMessage:
		h = x.Height
		r = x.Round
		label = "defer-parts"
	case *VoteMessage:
		h = x.Vote.Height
		r = x.Vote.Round
		label = "defer-prevote-"
		if x.Vote.Type == cmtproto.PrecommitType {
			label = "defer-precommit-"
		}
		label += docket.Hex(x.Vote.ValidatorAddress)
	default:
		return false
	}
	if cs.Height != h || cs.Round != r || !docket.Hold(label, h, r) {
		return false
	}
	if len(cs.rec.pending) > 8192 {
		panic("bounded test queue exceeded")
	}
	cs.rec.pending = append(cs.rec.pending, delayedPeer{mi, h, r})
	docket.Trace("defer", h, r, label)
	return true
}
func (cs *State) docketDrain() bool {
	if cs.rec == nil || len(cs.rec.pending) == 0 {
		return false
	}
	m := cs.rec.pending[0]
	if cs.Height == m.Height && cs.Round == m.Round {
		return false
	}
	cs.rec.pending = cs.rec.pending[1:]
	docket.Trace("deliver", cs.Height, cs.Round, fmt.Sprintf("%T", m.Msg.Msg))
	docket.Must(cs.wal.Write(m.Msg))
	cs.handleMsg(m.Msg)
	return true
}
