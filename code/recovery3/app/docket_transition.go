package app

import (
	"bytes"
	"errors"
	abci "github.com/cometbft/cometbft/abci/types"
	"github.com/cometbft/cometbft/docket"
)

func checkEpoch(s State) error {
	r := docket.Active()
	if r == nil {
		if s.TimeoutEpoch != "" {
			return errors.New("unexpected T epoch")
		}
		return nil
	}
	if s.TimeoutEpoch != r.Epoch() || len(s.Validators) != len(r.Members) {
		return errors.New("T epoch mismatch")
	}
	for i, m := range r.Members {
		if m.Address != s.Validators[i].Address {
			return errors.New("T membership mismatch")
		}
	}
	return nil
}
func projection(s State) []docket.Row {
	rows := make([]docket.Row, len(s.Validators))
	for i, v := range s.Validators {
		rows[i] = docket.Row{Address: v.Address, Weight: v.Weight, Priority: v.Priority}
	}
	return rows
}

// ABCI does not receive the preceding full BlockID. The engine also checks
// this field against its native predecessor before voting and applying.
func (a *Application) creation(raw []byte, height int64, creator []byte) (State, error) {
	s := cloneState(a.state)
	var bad State
	if height != s.Height+1 {
		return bad, errors.New("non-contiguous height")
	}
	if e := checkEpoch(s); e != nil {
		return bad, e
	}
	p, e := docket.Decode(raw)
	if e != nil {
		return bad, e
	}
	_, prior, e := marshalState(s)
	if e != nil {
		return bad, e
	}
	x, e := docket.New(*docket.Active(), height, p.Base.Previous, prior, projection(s))
	if e != nil {
		return bad, e
	}
	k, e := x.Author(raw, docket.Hex(creator))
	if e != nil {
		return bad, e
	}
	for i, v := range k.Rows {
		s.Validators[i].Priority = v.Priority
	}
	s.Height = height
	return s, nil
}

// Priorities in state are the result of the creation path, including its
// winner. Previewing the following leader does not spend another turn.
func (a *Application) postT(s State, claims [][]byte) (State, []byte, []byte, error) {
	for _, tx := range claims {
		if e := a.applyClaim(&s, tx, s.Height); e != nil {
			return State{}, nil, nil, e
		}
	}
	next, e := docket.Advance(projection(s), nil)
	if e != nil {
		return State{}, nil, nil, e
	}
	s.Proposer = next
	if e = validateState(s, a.config); e != nil {
		return State{}, nil, nil, e
	}
	raw, digest, e := marshalState(s)
	return s, raw, digest, e
}
func (a *Application) checkedProposal(txs [][]byte, height int64, creator []byte) (State, []byte, []byte, error) {
	if docket.Active() == nil {
		return a.verifyProposal(txs, height)
	}
	if len(txs) < 2 {
		return State{}, nil, nil, errors.New("missing T path or marker")
	}
	s, e := a.creation(txs[0], height, creator)
	if e != nil {
		return State{}, nil, nil, e
	}
	s, raw, digest, e := a.postT(s, txs[1:len(txs)-1])
	if e != nil {
		return State{}, nil, nil, e
	}
	marker, e := marshalProposalCommitment(height, digest)
	if e != nil || !bytes.Equal(marker, txs[len(txs)-1]) {
		return State{}, nil, nil, errors.New("bad T post-state marker")
	}
	return s, raw, digest, nil
}
func (a *Application) prepareT(req *abci.RequestPrepareProposal) (*abci.ResponsePrepareProposal, error) {
	if len(req.Txs) == 0 {
		return nil, errors.New("no T packet")
	}
	start, e := a.creation(req.Txs[0], req.Height, req.ProposerAddress)
	if e != nil {
		return nil, e
	}
	// All markers have equal width at fixed height. Reserve 11 bytes per
	// item for its protobuf field and length; check the final list in Comet.
	dummy, e := marshalProposalCommitment(req.Height, make([]byte, 32))
	if e != nil {
		return nil, e
	}
	size := int64(len(req.Txs[0]) + len(dummy) + 22)
	if req.MaxTxBytes >= 0 && size > req.MaxTxBytes {
		return nil, errors.New("T proof exceeds block limit")
	}
	selected := [][]byte{req.Txs[0]}
	tmp := cloneState(start)
	for _, tx := range req.Txs[1:] {
		cost := int64(len(tx)) + 11
		if req.MaxTxBytes >= 0 && cost > req.MaxTxBytes-size {
			continue
		}
		if a.applyClaim(&tmp, tx, req.Height) == nil {
			size += cost
			selected = append(selected, tx)
		}
	}
	_, _, hash, e := a.postT(start, selected[1:])
	if e != nil {
		return nil, e
	}
	marker, e := marshalProposalCommitment(req.Height, hash)
	if e != nil {
		return nil, e
	}
	return &abci.ResponsePrepareProposal{Txs: append(selected, marker)}, nil
}
