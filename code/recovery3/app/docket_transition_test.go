package app

import (
	"accuchain/tdsc/cometbft/workpolicy"
	"bytes"
	"context"
	"crypto/ed25519"
	"encoding/hex"
	abci "github.com/cometbft/cometbft/abci/types"
	ed "github.com/cometbft/cometbft/crypto/ed25519"
	enc "github.com/cometbft/cometbft/crypto/encoding"
	"github.com/cometbft/cometbft/docket"
	"sort"
	"testing"
)

func TestDocketABCI(t *testing.T) {
	r := docket.Rules{Version: docket.Version, Chain: "local"}
	native := []abci.ValidatorUpdate{}
	keys := map[string]ed25519.PrivateKey{}
	for i := 0; i < 4; i++ {
		pub := ed.GenPrivKey().PubKey()
		pk, e := enc.PubKeyToProto(pub)
		docket.Must(e)
		native = append(native, abci.ValidatorUpdate{PubKey: pk, Power: 1})
		name := docket.Hex(pub.Address())
		vk, sk := docket.Generate()
		keys[name] = sk
		r.Members = append(r.Members, docket.Member{Address: name, Power: 1, Key: vk})
	}
	sort.Slice(r.Members, func(i, j int) bool { return r.Members[i].Address < r.Members[j].Address })
	orig := docket.Active
	defer func() { docket.Active = orig }()
	docket.Active = func() *docket.Rules { return &r }
	issuer, _, e := ed25519.GenerateKey(nil)
	docket.Must(e)
	cfg := workpolicy.NewConfig(issuer)
	dir := t.TempDir()
	ctx := context.Background()
	a, e := NewApplication(dir, cfg)
	docket.Must(e)
	init, e := a.InitChain(ctx, &abci.RequestInitChain{ChainId: r.Chain, Validators: native})
	docket.Must(e)
	x, e := docket.New(r, 1, docket.ID("previous", 0), init.AppHash, projection(a.state))
	docket.Must(e)
	p := x.Empty()
	z, e := x.Replay(p)
	docket.Must(e)
	q := docket.QC{Body: z.Timeout}
	for _, m := range r.Members[:3] {
		q.Votes = append(q.Votes, docket.Share{Signer: m.Address, Signature: ed25519.Sign(keys[m.Address], docket.Hash("timeout", q.Body))})
	}
	p.Path = append(p.Path, q)
	k, e := x.Replay(p)
	docket.Must(e)
	author, e := hex.DecodeString(k.Leader)
	docket.Must(e)
	prep := &abci.RequestPrepareProposal{Height: 1, MaxTxBytes: 1 << 20, ProposerAddress: author, Txs: [][]byte{docket.Encode(p)}}
	resp, e := a.PrepareProposal(ctx, prep)
	docket.Must(e)
	check, e := a.CheckTx(ctx, &abci.RequestCheckTx{Tx: prep.Txs[0]})
	docket.Must(e)
	if check.Code == 0 {
		t.Fatal("control data admitted as user input")
	}
	prep.MaxTxBytes = 10
	if _, e = a.PrepareProposal(ctx, prep); e == nil {
		t.Fatal("oversized proof admitted")
	}
	txs := resp.Txs
	bad := append([]byte{}, txs[1]...)
	bad[len(bad)-3] ^= 1
	q.Votes[0].Signature[0] ^= 1
	tests := []struct {
		tx  [][]byte
		h   int64
		who []byte
	}{
		{txs[1:], 1, author}, {txs[:1], 1, author}, {txs, 2, author}, {txs, 1, make([]byte, 20)},
		{[][]byte{docket.Encode(p), txs[1]}, 1, author}, {[][]byte{txs[0], bad}, 1, author}, {[][]byte{txs[0], txs[0], txs[1]}, 1, author},
	}
	for i, v := range tests {
		got, err := a.ProcessProposal(ctx, &abci.RequestProcessProposal{Height: v.h, Txs: v.tx, ProposerAddress: v.who})
		if err != nil || got.IsAccepted() {
			t.Fatalf("process accepted case %d", i)
		}
		if _, e = a.FinalizeBlock(ctx, &abci.RequestFinalizeBlock{Height: v.h, Txs: v.tx, ProposerAddress: v.who}); e == nil || a.staged != nil {
			t.Fatalf("finalized case %d", i)
		}
	}
	got, e := a.ProcessProposal(ctx, &abci.RequestProcessProposal{Height: 1, Txs: txs, ProposerAddress: author})
	docket.Must(e)
	if !got.IsAccepted() {
		t.Fatal("correct prefix rejected")
	}
	final, e := a.FinalizeBlock(ctx, &abci.RequestFinalizeBlock{Height: 1, Txs: txs, ProposerAddress: author})
	docket.Must(e)
	if len(final.ValidatorUpdates) != 0 {
		t.Fatal("authority mutation")
	}
	_, e = a.Commit(ctx, &abci.RequestCommit{})
	docket.Must(e)
	restored, e := NewApplication(dir, cfg)
	docket.Must(e)
	info, e := restored.Info(ctx, &abci.RequestInfo{})
	docket.Must(e)
	if !bytes.Equal(info.LastBlockAppHash, final.AppHash) || !bytes.Equal(docket.Encode(projection(restored.state)), docket.Encode(k.Rows)) {
		t.Fatal("charged priority or digest mismatch")
	}
}
