// Optional local ABCI counter for the Docket laboratory fixtures.
// Both original binaries remain unmodified. These runs measure passes over
// fixture items only, never throughput or cryptographic CPU time.
package main

import (
	"bufio"
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"os"
	"strconv"
	"sync"
	"time"

	client "github.com/cometbft/cometbft/abci/client"
	server "github.com/cometbft/cometbft/abci/server"
	abci "github.com/cometbft/cometbft/abci/types"
)

type countApp struct {
	abci.Application
	skip int
	ids  map[string]int
	out  *json.Encoder
	mu   sync.Mutex
}

func need(b bool) {
	if !b {
		panic("unexpected fixture or response")
	}
}
func must(e error) {
	if e != nil {
		panic(e)
	}
}
func (a *countApp) record(method string, h int64, users [][]byte, code int) {
	ids := make([]int, len(users))
	for i, b := range users {
		id, ok := a.ids[string(b)]
		need(ok)
		ids[i] = id
	}
	a.mu.Lock()
	defer a.mu.Unlock()
	must(a.out.Encode([]any{method, h, ids, code}))
}
func (a *countApp) CheckTx(c context.Context, q *abci.RequestCheckTx) (*abci.ResponseCheckTx, error) {
	v, e := a.Application.CheckTx(c, q)
	must(e)
	name := "new"
	if q.Type == abci.CheckTxType_Recheck {
		name = "recheck"
	} else {
		need(q.Type == abci.CheckTxType_New)
	}
	a.record(name, 0, [][]byte{q.Tx}, int(v.Code))
	return v, e
}
func (a *countApp) PrepareProposal(c context.Context, q *abci.RequestPrepareProposal) (*abci.ResponsePrepareProposal, error) {
	v, e := a.Application.PrepareProposal(c, q)
	must(e)
	// Only make an exact two-pass claim on unclipped, wholly admitted lists.
	need(len(v.Txs) == len(q.Txs)+1)
	var room int64
	for i, b := range v.Txs {
		room += int64(len(b) + 11)
		if i < len(q.Txs) {
			need(bytes.Equal(b, q.Txs[i]))
		}
	}
	need(q.MaxTxBytes < 0 || room <= q.MaxTxBytes)
	a.record("prepare", q.Height, q.Txs[a.skip:], 0)
	return v, e
}
func (a *countApp) ProcessProposal(c context.Context, q *abci.RequestProcessProposal) (*abci.ResponseProcessProposal, error) {
	v, e := a.Application.ProcessProposal(c, q)
	must(e)
	need(v.Status == abci.ResponseProcessProposal_ACCEPT)
	a.record("process", q.Height, q.Txs[a.skip:len(q.Txs)-1], 0)
	return v, e
}
func (a *countApp) FinalizeBlock(c context.Context, q *abci.RequestFinalizeBlock) (*abci.ResponseFinalizeBlock, error) {
	v, e := a.Application.FinalizeBlock(c, q)
	must(e)
	need(len(v.TxResults) == len(q.Txs))
	for _, z := range v.TxResults {
		need(z.Code == 0)
	}
	a.record("finalize", q.Height, q.Txs[a.skip:len(q.Txs)-1], 0)
	return v, e
}
func main() {
	need(len(os.Args) == 4)
	i, e := strconv.Atoi(os.Args[1])
	must(e)
	need(i >= 0 && i < 4)
	label := os.Args[2]
	need(label == "A" || label == "D" || label == "T")
	data, e := os.Open(os.Args[3])
	must(e)
	ids := map[string]int{}
	s := bufio.NewScanner(data)
	for s.Scan() {
		b := s.Text()
		_, used := ids[b]
		need(!used && json.Valid([]byte(b)))
		ids[b] = len(ids)
	}
	must(s.Err())
	must(data.Close())
	need(len(ids) > 0)
	addr := fmt.Sprintf("tcp://127.0.0.%d:", 21+i)
	log, e := os.OpenFile(fmt.Sprintf("item-%d.ndjson", i), os.O_CREATE|os.O_WRONLY|os.O_EXCL, 0600)
	must(e)
	defer log.Close()
	// The fixture application starts during lab setup.
	var c client.Client
	for k := 0; k < 200; k++ {
		c = client.NewSocketClient(addr+"26658", true)
		if e = c.Start(); e == nil {
			break
		}
		time.Sleep(25 * time.Millisecond)
	}
	must(e)
	app := &countApp{Application: c, ids: ids, out: json.NewEncoder(log)}
	if label == "T" {
		app.skip = 1
	}
	engine := server.NewSocketServer(addr+"26660", app)
	must(engine.Start())
	<-engine.Quit()
}
