package consensus

import (
	"github.com/cometbft/cometbft/docket"
	"github.com/cometbft/cometbft/privval"
	"testing"
)

func TestDocketUnissuedTail(t *testing.T) {
	for _, name := range []string{"new step", "new height", "expiry", "advance", "stale", "spent", "uncovered", "nonvote", "future", "future guard", "trailing signature", "missing prior", "regression", "duplicated expiry"} {
		t.Run(name, func(t *testing.T) {
			pv := &privval.FilePV{}
			l := &pv.LastSignState
			l.Height = 5
			l.Round = 1
			l.Step = 2
			l.SignBytes = []byte("a")
			old := docket.Intent{Height: 5, Round: 1, Step: 2, Kind: "vote", Sign: []byte("a")}
			g := docket.Head{Height: 5, Entries: []docket.Intent{old}}
			next := docket.Intent{Height: 5, Round: 1, Step: 3, Kind: "vote"}
			valid := false
			switch name {
			case "new step":
				valid = true
			case "new height":
				next.Height = 6
				next.Round = 0
				next.Step = 2
				valid = true
			case "expiry", "advance":
				next.Kind = "timeout"
				if name == "advance" {
					next.Kind = "advance"
				}
				next.Step = 0
				valid = true
			case "stale":
				next.Round = 0
			case "spent":
				next.Step = 2
			case "uncovered":
				g.Entries = nil
			case "nonvote":
				next.Kind = "proposal"
				next.Step = 1
			case "future":
				l.Height = 6
			case "future guard":
				g.Height = 6
			case "trailing signature":
				l.SignBytes = []byte("b")
			case "missing prior":
				l.Height = 4
			case "regression":
				g.Entries = append(g.Entries, docket.Intent{Height: 5, Round: 3, Kind: "advance"})
			case "duplicated expiry":
				next.Kind = "timeout"
				next.Step = 0
				g.Entries = append(g.Entries, next)
			}
			if e := checkUnsignedTail(g, pv, next); (e == nil) != valid {
				t.Fatalf("unexpected admission: %v", e)
			}
		})
	}
}
