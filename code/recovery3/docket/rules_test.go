package docket

import (
	"bytes"
	"crypto/ed25519"
	"fmt"
	"math"
	"os"
	"path/filepath"
	"testing"
)

func fixture(n int) (Instance, map[string]ed25519.PrivateKey) {
	r := Rules{Version: Version, Chain: "local-regression"}
	keys := map[string]ed25519.PrivateKey{}
	rows := []Row{}
	for i := 1; i <= n; i++ {
		a := fmt.Sprintf("%040X", i)
		pub, key := Generate()
		keys[a] = key
		r.Members = append(r.Members, Member{a, 1, pub})
		rows = append(rows, Row{a, 1, 0})
	}
	rows[0].Weight = 2
	x, e := New(r, 9, ID("previous", 0), Hash("app", 0), rows)
	Must(e)
	return x, keys
}
func cert(x Instance, keys map[string]ed25519.PrivateKey, b Body, start int) QC {
	q := QC{Body: b}
	for _, m := range x.Config.Members[start : start+x.Config.Q()] {
		q.Votes = append(q.Votes, Share{m.Address, ed25519.Sign(keys[m.Address], Hash("timeout", b))})
	}
	return q
}
func TestDocketCycles(t *testing.T) {
	for _, n := range []int{4, 7, 10, 13, 16} {
		x, keys := fixture(n)
		p, alt := x.Empty(), x.Empty()
		seen := map[string]bool{}
		for r := 0; r <= n*2; r++ {
			if r%n == 0 {
				clear(seen)
			}
			a, e := x.Replay(p)
			Must(e)
			b, e := x.Replay(alt)
			Must(e)
			if seen[a.Leader] || a.Timeout != b.Timeout || int(a.Timeout.Cycle) != r/n || !bytes.Equal(Encode(a.Rows), Encode(b.Rows)) {
				t.Fatal("different signer set or cycle")
			}
			seen[a.Leader] = true
			if r == 2*n && a.Rows[0].Priority != int64(2*(n-1)+2-(n+1)) {
				t.Fatal("cycle drift")
			}
			p.Path = append(p.Path, cert(x, keys, a.Timeout, 0))
			alt.Path = append(alt.Path, cert(x, keys, b.Timeout, 1))
		}
	}
}
func TestDocketMalformed(t *testing.T) {
	x, keys := fixture(4)
	orig := x.Empty()
	for i := 0; i < 3; i++ {
		pick, e := x.Replay(orig)
		Must(e)
		orig.Path = append(orig.Path, cert(x, keys, pick.Timeout, 0))
	}
	for k, fn := range map[string]func(*Packet){
		"nil":                 func(p *Packet) { p.Path = nil },
		"over-limit":          func(p *Packet) { p.Path = make([]QC, MaxRound+1) },
		"foreign-epoch":       func(p *Packet) { p.Base.Epoch = ID("epoch", 0) },
		"chain":               func(p *Packet) { p.Base.Chain += "x" },
		"wrong-prior":         func(p *Packet) { p.Base.Previous = p.Base.PreState },
		"wrong-height":        func(p *Packet) { p.Base.Height++ },
		"duplicate":           func(p *Packet) { p.Path[0].Votes[2] = p.Path[0].Votes[1] },
		"reversed":            func(p *Packet) { v := p.Path[0].Votes; v[0], v[1] = v[1], v[0] },
		"q-minus-one":         func(p *Packet) { p.Path[0].Votes = p.Path[0].Votes[:2] },
		"damaged":             func(p *Packet) { p.Path[0].Votes[0].Signature[3] ^= 1 },
		"wrong-member":        func(p *Packet) { p.Path[0].Votes[0].Signer = fmt.Sprintf("%040X", 0) },
		"other-election":      func(p *Packet) { b := p.Path[0].Body; b.Proposer = x.Rows[1].Address; p.Path[0] = cert(x, keys, b, 0) },
		"signed-gap":          func(p *Packet) { p.Path = append(p.Path[:1], p.Path[2:]...) },
		"signed-wrong-reason": func(p *Packet) { b := p.Path[0].Body; b.Reason = "propose"; p.Path[0] = cert(x, keys, b, 0) },
		"signed-wrong-cycle":  func(p *Packet) { b := p.Path[1].Body; b.Cycle++; p.Path[1] = cert(x, keys, b, 0) },
		"signed-wrong-prefix": func(p *Packet) {
			b := p.Path[2].Body
			b.Prefix = p.Path[0].Body.Prefix
			p.Path[2] = cert(x, keys, b, 0)
		},
		"signed-wrong-schedule": func(p *Packet) {
			b := p.Path[2].Body
			b.Base.Schedule = b.Base.Previous
			p.Path[2] = cert(x, keys, b, 0)
		},
	} {
		t.Run(k, func(t *testing.T) {
			p, e := Decode(Encode(orig))
			Must(e)
			fn(&p)
			if _, e = x.Replay(p); e == nil {
				t.Fatal("accepted")
			}
		})
	}
	for _, raw := range [][]byte{append(Encode(orig), ' '), make([]byte, MaxProof+1), []byte("{"), []byte("null")} {
		if _, e := Decode(raw); e == nil {
			t.Fatal("noncanonical packet accepted")
		}
	}
}
func TestDocketBoundsAndIdentity(t *testing.T) {
	x, _ := fixture(4)
	x.Rows[0].Priority = math.MaxInt64
	if _, e := Advance(x.Rows, nil); e == nil {
		t.Fatal("addition wrapped")
	}
	for i := range x.Rows {
		x.Rows[i].Priority = math.MinInt64
	}
	if _, e := Advance(x.Rows, nil); e == nil {
		t.Fatal("debit wrapped")
	}
	x.Config.Members[0].Power = 2
	if x.Config.Check() == nil {
		t.Fatal("power mismatch")
	}
	x.Config.Members[0].Power = 1
	x.Config.Members[0].Key = x.Config.Members[1].Key
	if x.Config.Check() == nil {
		t.Fatal("duplicate key")
	}
}
func TestDocketIssueAfterReopen(t *testing.T) {
	x, keys := fixture(4)
	a := x.Rows[0].Address
	dir := filepath.Join(t.TempDir(), "local")
	Must(Init(dir, x.Config, Local{Address: a}, keys[a]))
	v, e := Open(dir, a, x.Config)
	Must(e)
	k, e := x.Replay(x.Empty())
	Must(e)
	if _, e = v.Issue(k.Timeout); e == nil {
		t.Fatal("unguarded emission")
	}
	intent := Intent{Kind: "timeout", Height: x.Base.Height, Sign: Hash("timeout", k.Timeout)}
	Must(v.Record(x.Base, intent))
	s, e := v.Issue(k.Timeout)
	Must(e)
	v, e = Open(dir, a, x.Config)
	Must(e)
	s2, e := v.Issue(k.Timeout)
	Must(e)
	if !bytes.Equal(s.Signature, s2.Signature) {
		t.Fatal("non-idempotent retry")
	}
	b := k.Timeout
	b.Reason = "other"
	intent.Sign = Hash("timeout", b)
	if v.Record(x.Base, intent) == nil {
		t.Fatal("same slot rewritten")
	}
	if _, e = v.Issue(b); e == nil {
		t.Fatal("changed issuance")
	}
	Must(os.WriteFile(filepath.Join(dir, "head.json"), []byte("{}"), 0600))
	if _, e = Open(dir, a, x.Config); e == nil {
		t.Fatal("guard ignored")
	}
}
