// Local measurement helper. Build inside the archived integration module as ./cmd/control.
// "payload" commits the same input bytes as opaque data, with no work policy.
// "generate" uses a fresh test-only policy produced by policytool keygen.
package main

import (
	"context"
	"crypto/sha256"
	"encoding/binary"
	"encoding/json"
	"flag"
	"fmt"
	"os"
	"os/signal"
	"path/filepath"
	"strings"
	"sync"
	"time"

	wp "accuchain/tdsc/cometbft/workpolicy"
	srv "github.com/cometbft/cometbft/abci/server"
	abci "github.com/cometbft/cometbft/abci/types"
	"github.com/cometbft/cometbft/libs/log"
	"github.com/cometbft/cometbft/version"
)

type checkpoint struct {
	Height int64
	Digest []byte
}
type payload struct {
	abci.BaseApplication
	mu           sync.Mutex
	path         string
	active       checkpoint
	pending      checkpoint
	seed, local  [][]byte
	head, staged int
}

func ok(e error) {
	if e != nil {
		panic(e)
	}
}

// Separate test-only FIFO. No mempool requests, faults, or restarts.
func (a *payload) PrepareProposal(_ context.Context, b *abci.RequestPrepareProposal) (*abci.ResponsePrepareProposal, error) {
	a.mu.Lock()
	defer a.mu.Unlock()
	if len(b.Txs) != 0 {
		panic("unexpected public tx")
	}
	ans := &abci.ResponsePrepareProposal{}
	if b.Height == 1 {
		ans.Txs = a.seed
	}
	if b.Height > 20 && b.Height <= 60 && a.head < len(a.local) {
		ans.Txs = [][]byte{a.local[a.head]}
	}
	return ans, nil
}
func (a *payload) Info(context.Context, *abci.RequestInfo) (*abci.ResponseInfo, error) {
	a.mu.Lock()
	defer a.mu.Unlock()
	return &abci.ResponseInfo{AppVersion: 1, Version: version.ABCIVersion, LastBlockHeight: a.active.Height, LastBlockAppHash: a.active.Digest}, nil
}
func (a *payload) FinalizeBlock(_ context.Context, b *abci.RequestFinalizeBlock) (*abci.ResponseFinalizeBlock, error) {
	a.mu.Lock()
	defer a.mu.Unlock()
	h := sha256.New()
	h.Write(a.active.Digest)
	var lenbuf [8]byte
	binary.BigEndian.PutUint64(lenbuf[:], uint64(b.Height))
	h.Write(lenbuf[:])
	res := make([]*abci.ExecTxResult, len(b.Txs))
	for i, t := range b.Txs {
		binary.BigEndian.PutUint64(lenbuf[:], uint64(len(t)))
		h.Write(lenbuf[:])
		h.Write(t)
		res[i] = &abci.ExecTxResult{Code: abci.CodeTypeOK}
	}
	a.staged = a.head
	if a.head < len(a.local) && len(b.Txs) == 1 && string(b.Txs[0]) == string(a.local[a.head]) {
		a.staged++
	}
	a.pending = checkpoint{b.Height, h.Sum(nil)}
	return &abci.ResponseFinalizeBlock{TxResults: res, AppHash: a.pending.Digest}, nil
}
func (a *payload) Commit(context.Context, *abci.RequestCommit) (*abci.ResponseCommit, error) {
	a.mu.Lock()
	defer a.mu.Unlock()
	x, e := json.Marshal(a.pending)
	if e != nil {
		return nil, e
	}
	if e = os.WriteFile(a.path+".tmp", append(x, '\n'), 0600); e != nil {
		return nil, e
	}
	if e = os.Rename(a.path+".tmp", a.path); e != nil {
		return nil, e
	}
	a.active = a.pending
	a.head = a.staged
	return &abci.ResponseCommit{}, nil
}
func generate(dir string, subjects []string, count int) {
	config, e := wp.LoadConfig(filepath.Join(dir, "policy-public.json"))
	ok(e)
	_, key, e := wp.LoadKeyFile(filepath.Join(dir, "policy-private.json"))
	ok(e)
	out, e := os.Create(filepath.Join(dir, "input.ndjson"))
	ok(e)
	defer out.Close()
	input := filepath.Join(dir, "input.txt")
	claims := make([]wp.SignedClaim, 0, count)
	for i := 0; i < count; i++ {
		// Exactly two 64-byte chunks, one fresh artifact and task ID per request.
		data := fmt.Sprintf("Artifact for the local application benchmark %012d\n%s", i, strings.Repeat("X", 54))
		ok(os.WriteFile(input, []byte(data), 0600))
		task, e := wp.BuildTask(input, fmt.Sprintf("job-%09d", i), 64)
		ok(e)
		if task.ChunkCount != 2 {
			panic("fixture size")
		}
		claim, e := wp.IssueClaim(config, key, task, subjects[i%len(subjects)], fmt.Sprintf("run-%09d", i), 1, 1000000)
		ok(e)
		ok(wp.VerifyClaim(config, claim, 2))
		raw, e := json.Marshal(claim)
		ok(e)
		_, e = out.Write(append(raw, '\n'))
		ok(e)
		claims = append(claims, claim)
	}
	// Decode is excluded. No networking or key generation in the timed loop.
	for k := 0; k < 7; k++ {
		t := time.Now()
		for i := 0; i < 2000; i++ {
			ok(wp.VerifyClaim(config, claims[i%count], 5))
		}
		fmt.Println(time.Since(t).Nanoseconds() / 2000)
	}
}
func main() {
	dir := flag.String("dir", "", "test directory")
	address := flag.String("listen", "", "local listener")
	mode := flag.String("mode", "payload", "generate or payload")
	subjects := flag.String("subjects", "", "comma-separated addresses")
	count := flag.Int("n", 384, "number of generated claims")
	flag.Parse()
	if *mode == "generate" {
		generate(*dir, strings.Split(*subjects, ","), *count)
		return
	}
	if !strings.HasPrefix(*address, "tcp://127.0.0.") {
		panic("loopback required")
	}
	ok(os.MkdirAll(*dir, 0700))
	a := &payload{path: filepath.Join(*dir, "opaque.json")}
	if b, e := os.ReadFile(a.path); e == nil {
		ok(json.Unmarshal(b, &a.active))
	} else if !os.IsNotExist(e) {
		panic(e)
	}
	var input struct{ Seed, Local [][]byte }
	raw, err := os.ReadFile("queue.json")
	ok(err)
	ok(json.Unmarshal(raw, &input))
	if len(input.Local) != 8 || len(input.Seed) != 6 {
		panic("bad fixture")
	}
	a.local = input.Local
	a.seed = input.Seed
	s, e := srv.NewServer(*address, "socket", a)
	ok(e)
	s.SetLogger(log.NewNopLogger())
	ok(s.Start())
	stop := make(chan os.Signal, 1)
	signal.Notify(stop, os.Interrupt)
	<-stop
	ok(s.Stop())
}
