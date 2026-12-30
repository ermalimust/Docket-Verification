// Test-only CometBFT signer for fresh seven-member fixtures. Runs on the
// validator's own loopback. Only proposals are withheld. FilePV handles all
// votes, including nil votes, exactly as in the stock node.
package main

import (
	"bytes"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"sort"
	"strconv"
	"time"

	"github.com/cometbft/cometbft/crypto/ed25519"
	"github.com/cometbft/cometbft/libs/log"
	"github.com/cometbft/cometbft/privval"
	cmt "github.com/cometbft/cometbft/proto/tendermint/types"
	"github.com/cometbft/cometbft/types"
)

func need(e error) {
	if e != nil {
		panic(e)
	}
}

type signer struct {
	*privval.FilePV
	chain  string
	who    string
	silent bool
	file   *os.File
}

func (s *signer) note(event string, h int64, r int32, data any) {
	if h > 41 {
		return
	}
	v, e := json.Marshal(map[string]any{"event": event, "h": h, "r": r, "data": data})
	need(e)
	_, e = s.file.Write(append(v, '\n'))
	need(e)
}
func (s *signer) SignVote(chain string, v *cmt.Vote) error {
	if chain != s.chain {
		return errors.New("fixture mismatch")
	}
	if err := s.FilePV.SignVote(chain, v); err != nil {
		return err
	}
	msg, err := types.VoteFromProto(v)
	if err != nil {
		return err
	}
	s.note("signed", v.Height, v.Round, msg)
	return nil
}
func (s *signer) SignProposal(chain string, p *cmt.Proposal) error {
	if chain != s.chain {
		return errors.New("fixture mismatch")
	}
	if p.Height == 7 && p.Round == 0 {
		need(os.WriteFile("lab/freeze.hit", []byte("ready"), 0600))
		start := time.Now()
		for {
			if _, err := os.Stat("lab/freeze.release"); err == nil {
				break
			}
			if time.Since(start) > 8*time.Second {
				panic("test start barrier expired")
			}
			time.Sleep(2 * time.Millisecond)
		}
	}
	if s.silent && p.Height >= 21 && p.Height <= 40 {
		s.note("silent", p.Height, p.Round, s.who)
		return errors.New("scheduled test proposal omission")
	}
	if err := s.FilePV.SignProposal(chain, p); err != nil {
		return err
	}
	s.note("proposed", p.Height, p.Round, fmt.Sprintf("%X", p.BlockID.Hash))
	return nil
}
func main() {
	if len(os.Args) != 2 {
		panic("expected a test slot")
	}
	slot, e := strconv.Atoi(os.Args[1])
	need(e)
	if slot < 0 || slot >= 7 {
		panic("test slot range")
	}
	doc, e := types.GenesisDocFromFile("net/config/genesis.json")
	need(e)
	if len(doc.Validators) != 7 || doc.InitialHeight != 1 {
		panic("fresh seven-member experiment required")
	}
	pv := privval.LoadFilePV("net/config/priv_validator_key.json", "net/data/priv_validator_state.json")
	if pv.LastSignState.Height != 0 || !bytes.Equal(doc.Validators[slot].Address, pv.GetAddress()) {
		panic("unexpected fixture")
	}
	members := []string{}
	for _, v := range doc.Validators {
		if v.Power != 1 {
			panic("unequal votes")
		}
		members = append(members, fmt.Sprintf("%X", v.Address))
	}
	sort.Strings(members)
	who := fmt.Sprintf("%X", pv.GetAddress())
	f, e := os.OpenFile("lab/events.ndjson", os.O_CREATE|os.O_EXCL|os.O_WRONLY, 0600)
	need(e)
	defer f.Close()
	stub := &signer{pv, doc.ChainID, who, who == members[0] || who == members[1], f}
	logger := log.NewNopLogger()
	addr := fmt.Sprintf("tcp://127.0.0.%d:26661", 21+slot)
	dial := privval.DialTCPFn(addr, 10*time.Second, ed25519.GenPrivKey())
	endpoint := privval.NewSignerDialerEndpoint(logger, dial, privval.SignerDialerEndpointRetryWaitInterval(40*time.Millisecond), privval.SignerDialerEndpointConnRetries(500))
	service := privval.NewSignerServer(endpoint, doc.ChainID, stub)
	need(service.Start())
	<-service.Quit()
}
