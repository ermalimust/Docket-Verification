package consensus

import (
	"bytes"
	"github.com/cometbft/cometbft/docket"
	"testing"
)

func TestDocketReplayTimer(t *testing.T) {
	b := docket.Body{Base: docket.Base{Height: 5, Chain: "lab", Epoch: "e", Previous: "parent"}, Round: 2, Slot: 2, Prefix: "P", Proposer: "M", Reason: "precommit-wait-elapsed"}
	view := func(x docket.Body) docket.Intent {
		return docket.Intent{Kind: "timeout", Height: x.Base.Height, Round: x.Round, LockRound: -1, ValidRound: -1, Proposer: x.Proposer, Prefix: x.Prefix, POL: -1, Sign: docket.Hash("timeout", x)}
	}
	a := view(b)
	d := recovery{}
	if repeat, err := d.repeatedExpiry(b, a); err != nil || repeat {
		t.Fatal("lost first expiry")
	}
	d.delayed = &b
	d.expired = &recordedExpiry{body: b, first: a}
	changed := view(b)
	changed.Valid = "new valid value"
	changed.ValidRound = b.Round
	for _, v := range []docket.Intent{a, changed} {
		if repeat, err := d.repeatedExpiry(b, v); err != nil || !repeat {
			t.Fatal("same signed timeout not recognized")
		}
	}
	if d.delayed == nil || *d.delayed != b || !bytes.Equal(docket.Encode(d.expired.first), docket.Encode(a)) {
		t.Fatal("pending publication or sealed intent lost")
	}
	for name, change := range map[string]func(*docket.Body){
		"previous": func(v *docket.Body) { v.Base.Previous = "X" },
		"epoch":    func(v *docket.Body) { v.Base.Epoch = "X" },
		"height":   func(v *docket.Body) { v.Base.Height++ },
		"round":    func(v *docket.Body) { v.Round++ },
		"prefix":   func(v *docket.Body) { v.Prefix = "X" },
		"proposer": func(v *docket.Body) { v.Proposer = "X" },
		"slot":     func(v *docket.Body) { v.Slot++ },
		"reason":   func(v *docket.Body) { v.Reason = "X" },
	} {
		t.Run(name, func(t *testing.T) {
			x := b
			change(&x)
			if _, err := d.repeatedExpiry(x, view(x)); err == nil {
				t.Fatal("changed body accepted")
			}
		})
	}
	bad := view(b)
	bad.Sign[0] ^= 1
	if _, err := d.repeatedExpiry(b, bad); err == nil {
		t.Fatal("changed digest accepted")
	}
	d.clearExpiry()
	if d.expired != nil || d.delayed != nil {
		t.Fatal("stale timer")
	}
	b.Round++
	if repeat, err := d.repeatedExpiry(b, view(b)); err != nil || repeat {
		t.Fatal("new round denied")
	}
}
