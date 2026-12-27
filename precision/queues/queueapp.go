// Application wrapper for the separate proposer-local queue experiment.
// Uses the same imported application and Go consensus engine as the lab.
// There are no changes to admission, verification, state or block hashing.
package main

import (
	"accuchain/tdsc/cometbft/app"
	"accuchain/tdsc/cometbft/workpolicy"
	"context"
	"encoding/json"
	"flag"
	"fmt"
	abciserver "github.com/cometbft/cometbft/abci/server"
	abci "github.com/cometbft/cometbft/abci/types"
	"github.com/cometbft/cometbft/libs/log"
	"os"
	"os/signal"
	"syscall"
)

type Adapter struct {
	*app.Application
	Seed, Local [][]byte
}

func must(err error) {
	if err != nil {
		panic(err)
	}
}
func (a *Adapter) PrepareProposal(ctx context.Context, r *abci.RequestPrepareProposal) (*abci.ResponsePrepareProposal, error) {
	if len(r.Txs) != 1 {
		return nil, fmt.Errorf("expected only the round tag")
	}
	q := *r
	q.Txs = append([][]byte(nil), r.Txs...)
	if r.Height == 1 {
		q.Txs = append(q.Txs, a.Seed...)
	}
	if r.Height > 20 && r.Height <= 40 {
		for _, raw := range a.Local {
			ok, err := a.CheckTx(ctx, &abci.RequestCheckTx{Tx: raw})
			if err != nil {
				return nil, err
			}
			if ok.Code == 0 {
				q.Txs = append(q.Txs, raw)
				break
			}
		}
	}
	return a.Application.PrepareProposal(ctx, &q)
}
func main() {
	listen := flag.String("listen", "", "local ABCI socket")
	dir := flag.String("state-dir", "data", "disposable application state")
	policy := flag.String("policy-config", "", "public issuer")
	flag.Parse()
	cfg, err := workpolicy.LoadConfig(*policy)
	must(err)
	normal, err := app.NewApplication(*dir, cfg)
	must(err)
	raw, err := os.ReadFile("queue.json")
	must(err)
	var input struct{ Seed, Local [][]byte }
	must(json.Unmarshal(raw, &input))
	if len(input.Local) != 8 || len(input.Seed) == 0 {
		panic("bad fixture")
	}
	server, err := abciserver.NewServer(*listen, "socket", &Adapter{normal, input.Seed, input.Local})
	must(err)
	server.SetLogger(log.NewTMLogger(log.NewSyncWriter(os.Stdout)))
	must(server.Start())
	ch := make(chan os.Signal, 1)
	signal.Notify(ch, os.Interrupt, syscall.SIGTERM)
	<-ch
	must(server.Stop())
}
