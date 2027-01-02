package app

import (
	"accuchain/tdsc/cometbft/workpolicy"
	"bytes"
	"context"
	"crypto/ed25519"
	"encoding/hex"
	"fmt"
	abci "github.com/cometbft/cometbft/abci/types"
	ed "github.com/cometbft/cometbft/crypto/ed25519"
	enc "github.com/cometbft/cometbft/crypto/encoding"
	"github.com/cometbft/cometbft/docket"
	"os"
	"sort"
	"testing"
)

func TestSignatureCacheParity(t *testing.T) {
	r := docket.Rules{Version: docket.Version, Chain: "local", Period: 6, Budget: 3, Mode: "work"}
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
	issuer, sk, e := ed25519.GenerateKey(nil)
	docket.Must(e)
	cfg := workpolicy.NewConfig(issuer)
	dir := t.TempDir()
	ctx := context.Background()
	a, e := NewApplication(dir, cfg)
	docket.Must(e)
	a.ConfigureSignatureCache(4, true)
	plain, e := NewApplication(t.TempDir(), cfg)
	docket.Must(e)
	_, e = plain.InitChain(ctx, &abci.RequestInitChain{ChainId: r.Chain, Validators: native})
	docket.Must(e)
	init, e := a.InitChain(ctx, &abci.RequestInitChain{ChainId: r.Chain, Validators: native})
	docket.Must(e)

	dir2 := t.TempDir()
	file := dir2 + "/x"
	var original []byte
	for h := int64(1); h <= 18; h++ {
		x, e := docket.New(r, h, docket.ID("previous", h), init.AppHash, projection(a.state))
		docket.Must(e)
		k, e := x.Replay(x.Empty())
		docket.Must(e)
		who, e := hex.DecodeString(k.Leader)
		docket.Must(e)
		txs := [][]byte{docket.Encode(x.Empty())}
		if h <= 6 {
			docket.Must(os.WriteFile(file, bytes.Repeat([]byte{byte(h)}, 128), 0600))
			task, e := workpolicy.BuildTask(file, fmt.Sprintf("job-%09d", h), 64)
			docket.Must(e)
			sign := func(i int, nonce string) []byte {
				t, e := workpolicy.IssueClaim(cfg, sk, task, r.Members[i].Address, nonce, 1, 1000)
				docket.Must(e)
				return docket.Encode(t)
			}
			txs = append(txs, sign(0, "original-123"), sign(1, "renamed-123"))
			if h == 1 {
				original = txs[2]
			}
		}
		req := &abci.RequestPrepareProposal{Height: h, MaxTxBytes: 1 << 20, ProposerAddress: who, Txs: txs}
		for _, raw := range txs[1:] {
			y, e := a.CheckTx(ctx, &abci.RequestCheckTx{Tx: raw})
			docket.Must(e)
			if y.Code != 0 {
				t.Fatal("fresh check")
			}
		}
		before, e := plain.PrepareProposal(ctx, req)
		docket.Must(e)
		res, e := a.PrepareProposal(ctx, req)
		if !bytes.Equal(docket.Encode(before), docket.Encode(res)) {
			t.Fatal("proposal changed")
		}
		docket.Must(e)
		if len(res.Txs) != 2+len(txs)/3 {
			t.Fatal("duplicate job in candidate")
		}
		p := &abci.RequestProcessProposal{Txs: res.Txs, Height: h, ProposerAddress: who}
		accepted, e := a.ProcessProposal(ctx, p)
		docket.Must(e)
		if !accepted.IsAccepted() {
			t.Fatal("bad valid proposal")
		}
		plainp, e := plain.ProcessProposal(ctx, p)
		docket.Must(e)
		if !plainp.IsAccepted() {
			t.Fatal("off rejected")
		}
		if h <= 6 {
			dupe := *p
			dupe.Txs = [][]byte{res.Txs[0], txs[1], txs[2], res.Txs[len(res.Txs)-1]}
			no, e := a.ProcessProposal(ctx, &dupe)
			docket.Must(e)
			if no.IsAccepted() {
				t.Fatal("cached semantic duplicate")
			}
		}
		wrong := *p
		wrong.ProposerAddress = make([]byte, 20)
		rejected, e := a.ProcessProposal(ctx, &wrong)
		docket.Must(e)
		if rejected.IsAccepted() {
			t.Fatal("bad proposer")
		}
		res2, e := a.FinalizeBlock(ctx, &abci.RequestFinalizeBlock{Txs: res.Txs, Height: h, ProposerAddress: who})
		docket.Must(e)
		if len(res2.ValidatorUpdates) > 0 {
			t.Fatal("voting set changed")
		}
		_, e = a.Commit(ctx, &abci.RequestCommit{})
		docket.Must(e)
		off, e := plain.FinalizeBlock(ctx, &abci.RequestFinalizeBlock{Txs: res.Txs, Height: h, ProposerAddress: who})
		docket.Must(e)
		_, e = plain.Commit(ctx, &abci.RequestCommit{})
		docket.Must(e)
		if !bytes.Equal(off.AppHash, res2.AppHash) || !bytes.Equal(docket.Encode(a.state), docket.Encode(plain.state)) {
			t.Fatal("digest divergence")
		}
		if h <= 6 {
			bad, e := a.CheckTx(ctx, &abci.RequestCheckTx{Tx: txs[1]})
			docket.Must(e)
			dup, e := a.CheckTx(ctx, &abci.RequestCheckTx{Tx: txs[2]})
			docket.Must(e)
			st := a.sigs.Snapshot()
			if bad.Code == 0 || dup.Code == 0 || st.Final.Hits == 0 || st.Check.Hits < 2 || st.Process.Hits == 0 || st.Prepare.Hits == 0 {
				t.Fatal("spent job accepted or missing reuse", st)
			}
		}
		fresh, e := NewApplication(dir, cfg)
		docket.Must(e)
		fresh.ConfigureSignatureCache(4, true)
		if fresh.sigs.Snapshot().Entries != 0 {
			t.Fatal("restart cache not empty")
		}
		docket.Must(e)
		if !bytes.Equal(docket.Encode(a.state), docket.Encode(fresh.state)) {
			t.Fatal("wrong restored view")
		}
		a = fresh
		if h%6 == 0 {
			for _, v := range a.state.Validators {
				if v.Work != 0 || v.Priority != 0 {
					t.Fatal("no reset")
				}
			}
		}
		w := int64(1)
		if h >= 6 && h < 12 {
			w = 4
		}
		if a.state.Validators[0].Weight != w*docket.Resolution {
			t.Fatal("activation/expiration")
		}
		bad, e := a.CheckTx(ctx, &abci.RequestCheckTx{Tx: original})
		docket.Must(e)
		if bad.Code == 0 {
			t.Fatal("consumed key admitted")
		}
		init.AppHash = res2.AppHash
	}
	raw, err := os.ReadFile(a.statePath)
	docket.Must(err)
	docket.Must(os.Remove(a.statePath))
	if _, e = NewApplication(dir, cfg); e == nil {
		t.Fatal("missing head accepted")
	}
	docket.Must(os.WriteFile(a.statePath, raw, 0600))
	docket.Must(os.WriteFile(a.jfile(4), []byte("{}"), 0600))
	if _, e = NewApplication(dir, cfg); e == nil {
		t.Fatal("damaged delta accepted")
	}
}
