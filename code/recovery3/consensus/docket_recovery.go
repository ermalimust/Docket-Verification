package consensus

import (
	"bytes"
	"context"
	"encoding/hex"
	"errors"
	"fmt"
	cstypes "github.com/cometbft/cometbft/consensus/types"
	"github.com/cometbft/cometbft/docket"
	"github.com/cometbft/cometbft/privval"
	cmtproto "github.com/cometbft/cometbft/proto/tendermint/types"
	sm "github.com/cometbft/cometbft/state"
	"github.com/cometbft/cometbft/types"
	"os"
	"time"
)

// Local WAL tag only. No change to Proposal, Vote, Commit or network tags.
const proofStep cstypes.RoundStepType = 250

type recovery struct {
	vault    *docket.Vault
	x        docket.Instance
	path     docket.Packet
	pick     docket.Pick
	target   int32
	cancel   context.CancelFunc
	verified bool
	cursor   int
	retry    *docket.Intent
	delayed  *docket.Body
	expired  *recordedExpiry
	pending  []delayedPeer
	tail     *docket.Intent
}

func (cs *State) docketBegin() error {
	rules := docket.Active()
	if rules == nil {
		return nil
	}
	pv, ok := cs.privValidator.(*privval.FilePV)
	if !ok || cs.privValidatorPubKey == nil {
		return errors.New("T requires a local FilePV")
	}
	owner := docket.Hex(cs.privValidatorPubKey.Address())
	v, e := docket.Open(os.Getenv("DOCKET_LOCAL"), owner, *rules)
	if e != nil {
		return e
	}
	if cs.Height < v.Log.Height || cs.Height < pv.LastSignState.Height {
		return errors.New("future signer state")
	}
	cs.rec = &recovery{vault: v}
	cs.proofReady = make(chan docket.Packet, 2)
	if e = cs.docketHeight(); e != nil {
		return e
	}
	if v.Log.Height == cs.Height {
		if v.Log.Base != cs.rec.x.Base {
			return errors.New("signer base mismatch")
		}
		cs.doWALCatchup = true
	}
	if e = cs.docketPV(pv); e != nil {
		return e
	}
	return cs.docketAnchor(pv)
}
func (cs *State) docketHeight() error {
	d := cs.rec
	if d == nil {
		return nil
	}
	if d.cancel != nil {
		d.cancel()
		d.cancel = nil
	}
	x, e := cs.blockExec.DocketInstance(cs.state)
	if e != nil {
		return e
	}
	d.clearExpiry()
	d.target = 0
	d.x = x
	d.path = x.Empty()
	d.pick, e = x.Replay(d.path)
	if e != nil {
		return e
	}
	cs.Validators = cs.docketProjection()
	docket.Trace("base", cs.Height, 0, x)
	return nil
}
func (cs *State) docketProjection() *types.ValidatorSet {
	d := cs.rec
	vals := cs.state.Validators.Copy()
	for _, row := range d.pick.Rows {
		a, e := hex.DecodeString(row.Address)
		docket.Must(e)
		_, v := vals.GetByAddressMut(a)
		if v == nil {
			panic("missing native address")
		}
		v.ProposerPriority = row.Priority
		if row.Address == d.pick.Leader {
			vals.Proposer = v.Copy()
		}
	}
	if docket.Hex(vals.GetProposer().Address) != d.pick.Leader || !bytes.Equal(vals.Hash(), cs.state.Validators.Hash()) {
		panic("authority changed")
	}
	return vals
}
func (cs *State) docketNeed(r int32) {
	d := cs.rec
	if r <= cs.Round || r > docket.MaxRound || r <= d.target || cs.Step == cstypes.RoundStepCommit {
		return
	}
	d.target = r
	if cs.replayMode || !d.verified {
		return
	}
	if d.cancel != nil {
		d.cancel()
	}
	ctx, stop := context.WithCancel(context.Background())
	d.cancel = stop
	go docket.Fetch(ctx, d.x, d.path, r, d.vault.Dir, d.vault.Local, cs.proofReady)
}
func (cs *State) docketReady(p docket.Packet) {
	cs.mtx.Lock()
	defer cs.mtx.Unlock()
	d := cs.rec
	r := int32(len(p.Path))
	if p.Base != d.x.Base || r <= cs.Round || cs.Step == cstypes.RoundStepCommit {
		return
	}
	if _, e := d.x.Replay(p); e != nil {
		return
	}
	docket.Must(d.vault.SavePath(p))
	ti := timeoutInfo{Height: cs.Height, Round: r, Step: proofStep}
	docket.Must(cs.wal.WriteSync(ti))
	cs.docketEnter(ti)
}
func (cs *State) docketEnter(ti timeoutInfo) {
	d := cs.rec
	if d == nil || ti.Height != cs.Height || ti.Round <= cs.Round || cs.Step == cstypes.RoundStepCommit {
		panic("invalid certified WAL transition")
	}
	p, e := d.vault.ReadPath(cs.Height, ti.Round)
	docket.Must(e)
	k, e := d.x.Replay(p)
	docket.Must(e)
	if int32(len(p.Path)) != ti.Round {
		panic("wrong certified WAL path")
	}
	old, e := d.x.Replay(docket.Packet{Base: p.Base, Path: p.Path[:cs.Round]})
	docket.Must(e)
	if old.Root != d.pick.Root {
		panic("prefix fork")
	}
	if d.cancel != nil {
		d.cancel()
		d.cancel = nil
	}
	d.path = p
	d.pick = k
	d.clearExpiry()
	d.target = ti.Round
	if !cs.replayMode {
		docket.Gate("advance-before-intent", ti.Height, ti.Round)
	}
	cs.docketRecord(cs.docketView("advance", 0, k.Root, ti.Round))
	docket.Trace("advance", cs.Height, ti.Round, map[string]any{"proof": p, "leader": k.Leader, "lock": blockKey(cs.LockedBlock, cs.LockedBlockParts), "replay": cs.replayMode})
	cs.enterNewRound(ti.Height, ti.Round)
	// A future-round precommit set can have arrived before the side proof.
	if cs.Height == ti.Height && cs.Round == ti.Round && cs.Step < cstypes.RoundStepCommit {
		votes := cs.Votes.Precommits(ti.Round)
		if id, ok := votes.TwoThirdsMajority(); ok && len(id.Hash) > 0 {
			cs.enterCommit(ti.Height, ti.Round)
			return
		}
		if votes.HasTwoThirdsAny() {
			cs.enterPrecommitWait(ti.Height, ti.Round)
		}
	}
}

// WAL replay can re-arm a native precommit-wait timer whose first expiry
// has already been replayed. A late polka can change the local valid view
// before the second callback. It does not create another timeout slot.
type recordedExpiry struct {
	body  docket.Body
	first docket.Intent
}

func (d *recovery) clearExpiry() {
	d.delayed = nil
	d.expired = nil
}
func (d *recovery) repeatedExpiry(b docket.Body, t docket.Intent) (bool, error) {
	if t.Kind != "timeout" || t.Height != b.Base.Height || t.Round != b.Round || t.Step != 0 ||
		t.Prefix != b.Prefix || t.Proposer != b.Proposer || !bytes.Equal(t.Sign, docket.Hash("timeout", b)) {
		return false, errors.New("timeout does not bind active context")
	}
	if d.expired == nil {
		return false, nil
	}
	if d.expired.body != b || !bytes.Equal(d.expired.first.Sign, t.Sign) {
		return false, errors.New("changed timeout after first expiry")
	}
	return true, nil
}
func (cs *State) docketExpiry(ti timeoutInfo) {
	d := cs.rec
	if cs.Step == cstypes.RoundStepCommit || ti.Height != cs.Height || ti.Round != cs.Round || !cs.TriggeredTimeoutPrecommit || !cs.Votes.Precommits(cs.Round).HasTwoThirdsAny() {
		return
	}
	if cs.Round >= docket.MaxRound {
		docket.Trace("limit", cs.Height, cs.Round, "no further opportunity")
		return
	}
	b := d.pick.Timeout
	if b.Round != cs.Round || b.Base.Height != cs.Height {
		panic("stale T expiry")
	}
	t := cs.docketView("timeout", 0, "", -1)
	t.Sign = docket.Hash("timeout", b)
	repeated, err := d.repeatedExpiry(b, t)
	docket.Must(err)
	if repeated {
		docket.Trace("duplicate-expiry", cs.Height, cs.Round, map[string]any{"first": d.expired.first, "again": t, "replay": cs.replayMode})
		return
	}
	if !cs.replayMode {
		docket.Must(cs.wal.FlushAndSync())
	}
	if !cs.replayMode {
		docket.Gate("timeout-before-intent", ti.Height, ti.Round)
	}
	cs.docketRecord(t)
	d.expired = &recordedExpiry{body: b, first: t}
	if cs.replayMode {
		d.delayed = &b
	} else {
		docket.Trace("expiry", cs.Height, cs.Round, t)
		if !docket.Gate("before-publish", cs.Height, cs.Round) {
			docket.Must(d.vault.Publish(b))
		}
	}
	cs.docketNeed(cs.Round + 1)
}
func blockKey(b *types.Block, parts *types.PartSet) string {
	if b == nil {
		return ""
	}
	if parts == nil {
		panic("missing block parts")
	}
	return voteKey(types.BlockID{Hash: b.Hash(), PartSetHeader: parts.Header()})
}
func voteKey(b types.BlockID) string {
	if b.IsZero() {
		return ""
	}
	return docket.ID("block-id", b.ToProto())
}
func (cs *State) docketView(kind string, step int8, block string, pol int32) docket.Intent {
	d := cs.rec
	return docket.Intent{Kind: kind, Height: cs.Height, Round: cs.Round, Lock: blockKey(cs.LockedBlock, cs.LockedBlockParts),
		Valid: blockKey(cs.ValidBlock, cs.ValidBlockParts), LockRound: cs.LockedRound, ValidRound: cs.ValidRound,
		Proposer: d.pick.Leader, Prefix: d.pick.Root, Block: block, POL: pol, Step: step}
}

// Check the outer envelope separately from the original block. A previous
// POL must be for this exact BlockID, not merely any two-thirds majority.
func (cs *State) docketEnvelope() bool {
	b, p := cs.ProposalBlock, cs.Proposal
	if b == nil || p == nil || len(b.Txs) < 2 || p.Round != cs.Round || p.Height != cs.Height || !p.BlockID.Equals(types.BlockID{Hash: b.Hash(), PartSetHeader: cs.ProposalBlockParts.Header()}) {
		return false
	}
	path, e := docket.Decode(b.Txs[0])
	if e != nil {
		return false
	}
	creation := int32(len(path.Path))
	if p.POLRound < 0 {
		return creation == cs.Round && docket.Hex(b.ProposerAddress) == cs.rec.pick.Leader
	}
	if creation > p.POLRound || p.POLRound >= cs.Round {
		return false
	}
	prev := cs.Votes.Prevotes(p.POLRound)
	if prev == nil {
		return false
	}
	id, ok := prev.TwoThirdsMajority()
	return ok && id.Equals(p.BlockID)
}

// The handshake may already have completed an application transition
// after SaveBlock but before EndHeightMessage reached the WAL.
func (cs *State) docketAnchor(pv *privval.FilePV) error {
	h := cs.state.LastBlockHeight
	if h == 0 {
		return nil
	}
	if cs.rec.vault.Log.Height >= cs.Height || pv.LastSignState.Height >= cs.Height {
		return nil
	}
	reader, found, e := cs.wal.SearchForEndHeight(h, &WALSearchOptions{})
	if reader != nil {
		defer reader.Close()
	}
	if e != nil {
		return e
	}
	if found {
		return nil
	}
	if cs.blockStore.Height() != h || cs.state.LastValidators == nil {
		return errors.New("no complete committed predecessor")
	}
	b := cs.blockStore.LoadBlock(h)
	if e = sm.CheckDocketAnchor(cs.state, b); e != nil {
		return e
	}
	c := cs.blockStore.LoadSeenCommit(h)
	if c == nil {
		return errors.New("missing native commit for recovery")
	}
	if e = cs.state.LastValidators.VerifyCommit(cs.state.ChainID, cs.state.LastBlockID, h, c); e != nil {
		return e
	}
	if e = cs.wal.WriteSync(EndHeightMessage{Height: h}); e != nil {
		return e
	}
	docket.Trace("anchored", h, c.Round, voteKey(cs.state.LastBlockID))
	return nil
}

// The last native signature may trail the final durable intent by one
// operation (death between the write-ahead barrier and FilePV).
func (cs *State) docketPV(pv *privval.FilePV) error {
	l := pv.LastSignState
	g := cs.rec.vault.Log
	if l.Height > 0 && !cs.privValidatorPubKey.VerifySignature(l.SignBytes, l.Signature) {
		return errors.New("invalid FilePV signature")
	}
	if l.Height < cs.Height && g.Height < cs.Height {
		return nil
	}
	var signed []docket.Intent
	for _, a := range g.Entries {
		if a.Step > 0 {
			signed = append(signed, a)
		}
	}
	if l.Height == cs.Height {
		if g.Height != cs.Height {
			return errors.New("FilePV ahead of guard")
		}
		for i := len(signed) - 1; i >= 0 && i >= len(signed)-2; i-- {
			a := signed[i]
			if a.Height == l.Height && a.Round == l.Round && a.Step == l.Step && bytes.Equal(a.Sign, l.SignBytes) {
				return nil
			}
		}
		return errors.New("FilePV slot or sign bytes disagree with guard")
	}
	if len(signed) > 1 {
		return errors.New("FilePV behind intents")
	}
	return nil
}
func (cs *State) docketNext(kind string) *docket.Intent {
	d := cs.rec
	g := d.vault.Log
	if g.Height != cs.Height || d.cursor >= len(g.Entries) {
		return nil
	}
	a := g.Entries[d.cursor]
	if a.Kind != kind {
		return nil
	}
	return &a
}
func (cs *State) docketRecord(t docket.Intent) {
	d := cs.rec
	if cs.replayMode {
		want := cs.docketNext(t.Kind)
		if want == nil && cs.docketStage(t) {
			return
		}
		if want == nil || !bytes.Equal(docket.Encode(*want), docket.Encode(t)) {
			panic(fmt.Sprintf("T replay divergence at %s/%d/%d", t.Kind, t.Height, t.Round))
		}
		d.cursor++
		docket.Trace("reconstructed", t.Height, t.Round, t)
		return
	}
	if !d.verified {
		panic("signature barrier closed")
	}
	docket.Must(d.vault.Record(d.x.Base, t))
	docket.Trace("intent", t.Height, t.Round, t)
}
func (cs *State) docketProposalReplay() {
	// No proposal construction, signing or transmission while replaying.
	// The original complete signed message, if present, comes from the WAL.
	a := cs.docketNext("proposal")
	if a == nil || a.Height != cs.Height || a.Round != cs.Round {
		return
	}
	t := cs.docketView("proposal", 1, a.Block, cs.ValidRound)
	if t.POL >= 0 && t.Valid != t.Block {
		panic("invalid replayed re-proposal")
	}
	t.Time = a.Time
	t.Sign = a.Sign
	cs.docketRecord(t)
}
func (cs *State) docketProposal(p *types.Proposal) {
	t := cs.docketView("proposal", 1, voteKey(p.BlockID), p.POLRound)
	t.Time = p.Timestamp.UnixNano()
	t.Sign = types.ProposalSignBytes(cs.state.ChainID, p.ToProto())
	cs.docketRecord(t)
}
func (cs *State) docketVote(v *types.Vote) {
	d := cs.rec
	if v.Type == cmtproto.PrecommitType && !v.BlockID.IsZero() {
		id, ok := cs.Votes.Prevotes(cs.Round).TwoThirdsMajority()
		if !ok || !id.Equals(v.BlockID) || cs.LockedRound != cs.Round || blockKey(cs.LockedBlock, cs.LockedBlockParts) != voteKey(id) {
			panic("unjustified non-nil precommit")
		}
		ok, e := cs.blockExec.ProcessProposal(cs.LockedBlock, cs.state)
		docket.Must(e)
		if !ok {
			panic("unacceptable locked content")
		}
	}
	if cs.replayMode {
		a := cs.docketNext("vote")
		if a != nil {
			v.Timestamp = time.Unix(0, a.Time).UTC()
		} else {
			v.Timestamp = cs.voteTime()
		}
	} else if d.retry != nil {
		v.Timestamp = time.Unix(0, d.retry.Time).UTC()
	}
	t := cs.docketView("vote", int8(v.Type)+1, voteKey(v.BlockID), -1)
	t.Time = v.Timestamp.UnixNano()
	t.Sign = types.VoteSignBytes(cs.state.ChainID, v.ToProto())
	if !cs.replayMode && d.retry == nil {
		if v.Type == cmtproto.PrevoteType {
			docket.Gate("prevote-before-intent", cs.Height, cs.Round)
		}
		if v.Type == cmtproto.PrecommitType && !v.BlockID.IsZero() {
			docket.Gate("lock-before-intent", cs.Height, cs.Round)
		}
	}
	cs.docketRecord(t)
	if !cs.replayMode && v.Type == cmtproto.PrecommitType && !v.BlockID.IsZero() {
		docket.Gate("locked-before-sign", cs.Height, cs.Round)
	}
}
func (cs *State) docketRebuildVote(kind cmtproto.SignedMsgType, hash []byte, header types.PartSetHeader) {
	a := cs.privValidatorPubKey.Address()
	i, _ := cs.Validators.GetByAddress(a)
	cs.docketVote(&types.Vote{ValidatorAddress: a, ValidatorIndex: i, Height: cs.Height, Round: cs.Round, Type: kind, BlockID: types.BlockID{Hash: hash, PartSetHeader: header}})
}

// A kill may fall between syncing the input WAL record and sealing the
// resulting operation. Only stage ONE unissued terminal operation. No
// signatures or disk edits are allowed while replay is still in progress.
func (cs *State) docketStage(t docket.Intent) bool {
	d := cs.rec
	g := d.vault.Log
	if d.tail != nil || t.Height != cs.Height || g.Height > cs.Height {
		return false
	}
	if g.Height == cs.Height && d.cursor != len(g.Entries) {
		return false
	}
	if t.Kind != "advance" && t.Kind != "timeout" && t.Kind != "vote" {
		return false
	}
	pv := cs.privValidator.(*privval.FilePV)
	if err := checkUnsignedTail(g, pv, t); err != nil {
		return false
	}
	d.tail = &t
	return true
}
func checkUnsignedTail(g docket.Head, pv *privval.FilePV, t docket.Intent) error {
	l := pv.LastSignState
	if l.Height > t.Height || g.Height > t.Height {
		return errors.New("future signing history")
	}
	if t.Kind == "vote" {
		if t.Step != 2 && t.Step != 3 {
			return errors.New("invalid vote step")
		}
		if l.Height == t.Height && (l.Round > t.Round || l.Round == t.Round && l.Step >= t.Step) {
			return errors.New("already signed or stale")
		}
	} else if t.Step != 0 || t.Kind != "timeout" && t.Kind != "advance" {
		return errors.New("not an unsigned terminal event")
	}
	var prior *docket.Intent
	if g.Height == t.Height {
		for i := range g.Entries {
			a := &g.Entries[i]
			if a.Round > t.Round || a.Round == t.Round && a.Kind == t.Kind && a.Step == t.Step {
				return errors.New("reused or regressing slot")
			}
			if a.Step > 0 {
				prior = a
			}
		}
	}
	if prior == nil {
		if l.Height == t.Height {
			return errors.New("no guard for current signature")
		}
		return nil
	}
	if prior.Height != l.Height || prior.Round != l.Round || prior.Step != l.Step || !bytes.Equal(prior.Sign, l.SignBytes) {
		return errors.New("unresolved earlier signature")
	}
	return nil
}
func (cs *State) docketSealTail() error {
	d := cs.rec
	if d.tail == nil {
		return nil
	}
	a := *d.tail
	if a.Height != cs.Height || cs.Step == cstypes.RoundStepCommit {
		return errors.New("stale replay tail")
	}
	pv := cs.privValidator.(*privval.FilePV)
	if e := checkUnsignedTail(d.vault.Log, pv, a); e != nil {
		return e
	}
	switch a.Kind {
	case "vote":
		if a.Round != cs.Round {
			return errors.New("wrong vote round")
		}
		fresh := cs.docketView("vote", a.Step, a.Block, -1)
		fresh.Time = a.Time
		fresh.Sign = a.Sign
		if !bytes.Equal(docket.Encode(a), docket.Encode(fresh)) {
			return errors.New("vote view changed during replay")
		}
		votes := cs.Votes.Prevotes(cs.Round)
		if a.Step == 3 {
			votes = cs.Votes.Precommits(cs.Round)
		}
		if votes == nil || votes.GetByAddress(cs.privValidatorPubKey.Address()) != nil {
			return errors.New("unsigned vote already in WAL")
		}
	case "timeout":
		if a.Round != cs.Round || d.delayed == nil || !bytes.Equal(a.Sign, docket.Hash("timeout", d.pick.Timeout)) || *d.delayed != d.pick.Timeout {
			return errors.New("wrong expiry")
		}
	case "advance":
		if a.POL != cs.Round || a.Round >= a.POL || a.Block != d.pick.Root {
			return errors.New("wrong replayed prefix")
		}
	default:
		return errors.New("unexpected terminal record")
	}
	// The WAL and all earlier signed slots have now been verified. Seal the
	// new operation before the barrier can release a vote or a timeout.
	if e := d.vault.Record(d.x.Base, a); e != nil {
		return e
	}
	d.cursor++
	d.tail = nil
	docket.Trace("sealed-tail", cs.Height, cs.Round, a)
	return cs.docketPV(pv)
}

func (cs *State) docketResume() error {
	d := cs.rec
	if d == nil {
		return nil
	}
	g := d.vault.Log
	if g.Height == cs.Height && d.cursor != len(g.Entries) {
		return errors.New("WAL does not cover outstanding signing/advance intents")
	}
	if e := cs.docketPV(cs.privValidator.(*privval.FilePV)); e != nil {
		return e
	}
	if len(d.path.Path) != int(cs.Round) {
		return errors.New("WAL did not restore certified round")
	}
	if cs.LockedBlock != nil {
		set := cs.Votes.Prevotes(cs.LockedRound)
		if set == nil {
			return errors.New("missing replayed prevotes")
		}
		id, ok := set.TwoThirdsMajority()
		if !ok || voteKey(id) != blockKey(cs.LockedBlock, cs.LockedBlockParts) {
			return errors.New("replayed lock has no matching polka")
		}
	}
	if cs.ValidBlock != nil {
		set := cs.Votes.Prevotes(cs.ValidRound)
		if set == nil {
			return errors.New("missing replayed valid round")
		}
		id, ok := set.TwoThirdsMajority()
		if !ok || voteKey(id) != blockKey(cs.ValidBlock, cs.ValidBlockParts) {
			return errors.New("valid block has no matching polka")
		}
	}
	if e := cs.docketSealTail(); e != nil {
		return e
	}
	g = d.vault.Log
	var resume func()
	if err := func() error {
		if g.Height != cs.Height || d.cursor == 0 || cs.Step == cstypes.RoundStepCommit {
			return nil
		}
		a := g.Entries[d.cursor-1]
		if a.Kind != "vote" || a.Round != cs.Round {
			return nil
		}
		// Re-submit only the exact last planned vote if the internal message
		// had not yet reached the WAL. FilePV reuses an already-signed H/R/S.
		typ := cmtproto.SignedMsgType(a.Step - 1)
		votes := cs.Votes.Prevotes(cs.Round)
		if typ == cmtproto.PrecommitType {
			votes = cs.Votes.Precommits(cs.Round)
		}
		if own := votes.GetByAddress(cs.privValidatorPubKey.Address()); own != nil {
			if voteKey(own.BlockID) != a.Block || !bytes.Equal(types.VoteSignBytes(cs.state.ChainID, own.ToProto()), a.Sign) {
				return errors.New("local vote conflicts with intent")
			}
			return nil
		}
		var id types.BlockID
		var block *types.Block
		if a.Block != "" {
			if a.Block == blockKey(cs.LockedBlock, cs.LockedBlockParts) {
				id = types.BlockID{Hash: cs.LockedBlock.Hash(), PartSetHeader: cs.LockedBlockParts.Header()}
				block = cs.LockedBlock
			} else if typ == cmtproto.PrevoteType && a.Block == blockKey(cs.ProposalBlock, cs.ProposalBlockParts) {
				id = types.BlockID{Hash: cs.ProposalBlock.Hash(), PartSetHeader: cs.ProposalBlockParts.Header()}
			} else {
				return errors.New("missing block for pending vote")
			}
		}
		resume = func() {
			d.retry = &a
			docket.Trace("resume-vote", cs.Height, cs.Round, a)
			cs.signAddVote(typ, id.Hash, id.PartSetHeader, block)
			d.retry = nil
		}
		return nil
	}(); err != nil {
		return err
	}
	if e := d.vault.Serve(d.x.Config, cs.Quit()); e != nil {
		return e
	}
	docket.Trace("barrier-open", cs.Height, cs.Round, map[string]any{"covered": d.cursor, "view": cs.docketView("restored", 0, "", -1)})
	d.verified = true
	if d.delayed != nil {
		docket.Must(d.vault.Publish(*d.delayed))
		d.delayed = nil
	}
	target := d.target
	d.target = 0
	if target > cs.Round {
		cs.docketNeed(target)
	}
	if resume != nil {
		resume()
	}
	return nil
}
