package state

import (
	"bytes"
	"errors"
	"github.com/cometbft/cometbft/docket"
	"github.com/cometbft/cometbft/types"
)

func (e *BlockExecutor) DocketInstance(s State) (docket.Instance, error) {
	var bad docket.Instance
	r := docket.Active()
	if r == nil || r.Chain != s.ChainID || s.InitialHeight != 1 || s.Validators.Size() != len(r.Members) || s.ConsensusParams.ABCI.VoteExtensionsEnabled(s.LastBlockHeight+1) {
		return bad, errors.New("T requires static matching chain and no extensions")
	}
	for _, v := range s.Validators.Validators {
		for _, k := range r.Members {
			if bytes.Equal(k.Key, v.PubKey.Bytes()) {
				return bad, errors.New("native and timeout keys must differ")
			}
		}
		m := r.Find(docket.Hex(v.Address))
		if m == nil || m.Power != v.VotingPower || !bytes.Equal(v.PubKey.Address(), v.Address) {
			return bad, errors.New("authority mismatch")
		}
	}
	rows := make([]docket.Row, len(r.Members))
	if s.LastBlockHeight == 0 {
		for i, m := range r.Members {
			rows[i] = docket.Row{Address: m.Address, Weight: 1}
		}
	} else {
		resp, err := e.store.LoadFinalizeBlockResponse(s.LastBlockHeight)
		if err != nil {
			return bad, err
		}
		a, ok, err := loadAccuChainCommittedState(resp, s.LastBlockHeight, s.AppHash)
		if err != nil {
			return bad, err
		}
		if !ok || a.TimeoutEpoch != r.Epoch() || len(a.Validators) != len(rows) {
			return bad, errors.New("missing predecessor projection")
		}
		for i, v := range a.Validators {
			rows[i] = docket.Row{Address: v.Address, Weight: v.Weight, Priority: v.Priority}
		}
	}
	return docket.New(*r, s.LastBlockHeight+1, docket.ID("previous", s.LastBlockID.ToProto()), s.AppHash, rows)
}
func (e *BlockExecutor) checkDocket(s State, b *types.Block) error {
	if docket.Active() == nil {
		return nil
	}
	if b == nil || b.Height != s.LastBlockHeight+1 || !b.LastBlockID.Equals(s.LastBlockID) || !bytes.Equal(b.AppHash, s.AppHash) || len(b.Txs) < 2 {
		return errors.New("bad T block context")
	}
	x, err := e.DocketInstance(s)
	if err != nil {
		return err
	}
	_, err = x.Author(b.Txs[0], docket.Hex(b.ProposerAddress))
	return err
}

// Bind the completion marker to the exact already-decided value.
func CheckDocketAnchor(s State, b *types.Block) error {
	if b == nil || b.Height != s.LastBlockHeight || b.ChainID != s.ChainID {
		return errors.New("wrong stored T anchor")
	}
	if e := b.ValidateBasic(); e != nil {
		return e
	}
	parts, e := b.MakePartSet(types.BlockPartSizeBytes)
	if e != nil {
		return e
	}
	id := types.BlockID{Hash: b.Hash(), PartSetHeader: parts.Header()}
	if !id.Equals(s.LastBlockID) {
		return errors.New("stored T BlockID mismatch")
	}
	digest, found, e := loadAccuChainProposalCommitment(b.Txs, b.Height)
	if e != nil || !found || !bytes.Equal(digest, s.AppHash) {
		return errors.New("stored T application mismatch")
	}
	return nil
}
