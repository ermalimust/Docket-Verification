// Reparse the saved RPC blocks and verify native evidence with v0.39.3.
// The separate Python audit recomputes Docket independently of Go.
package main

import (
	"bytes"
	"compress/gzip"
	"encoding/json"
	"errors"
	"fmt"
	"github.com/cometbft/cometbft/crypto/ed25519"
	"github.com/cometbft/cometbft/docket"
	cmtjson "github.com/cometbft/cometbft/libs/json"
	"github.com/cometbft/cometbft/types"
	"io"
	"os"
	"path/filepath"
)

type run struct {
	Genesis []struct {
		Address string
		Power   int64                  `json:"power,string"`
		Key     struct{ Value []byte } `json:"pub_key"`
	}
	Rules   docket.Rules
	Blocks  []json.RawMessage
	Commits []json.RawMessage
	States  []string
	Events  [][]struct {
		Event string
		H     int64
		R     int32
		Data  json.RawMessage
	}
}

func check(b bool, s string) {
	if !b {
		panic(errors.New(s))
	}
}
func audit(name string) {
	f, e := os.Open(name)
	docket.Must(e)
	defer f.Close()
	gz, e := gzip.NewReader(f)
	docket.Must(e)
	defer gz.Close()
	raw, e := io.ReadAll(io.LimitReader(gz, 64<<20))
	docket.Must(e)
	var x run
	docket.Must(json.Unmarshal(raw, &x))
	docket.Must(x.Rules.Check())
	validators := []*types.Validator{}
	members := map[string]ed25519.PubKey{}
	for _, g := range x.Genesis {
		key := ed25519.PubKey(g.Key.Value)
		m := x.Rules.Find(g.Address)
		check(m != nil && m.Power == g.Power && docket.Hex(key.Address()) == g.Address, "authority")
		members[g.Address] = key
		validators = append(validators, types.NewValidator(key, g.Power))
	}
	set := types.NewValidatorSet(validators)
	chain := x.Rules.Chain
	check(len(x.Blocks) == len(x.Commits) && len(x.States) == len(x.Blocks) && len(x.Blocks) > 0 && len(members) == len(x.Rules.Members), "trial dimensions")
	var prev types.BlockID
	ids := map[int64]types.BlockID{}
	for i, b := range x.Blocks {
		var entry struct {
			ID    types.BlockID `json:"block_id"`
			Block *types.Block  `json:"block"`
		}
		var c types.Commit
		docket.Must(cmtjson.Unmarshal(b, &entry))
		docket.Must(cmtjson.Unmarshal(x.Commits[i], &c))
		block := entry.Block
		docket.Must(block.ValidateBasic())
		docket.Must(c.ValidateBasic())
		parts, e := block.MakePartSet(types.BlockPartSizeBytes)
		docket.Must(e)
		id := types.BlockID{Hash: block.Hash(), PartSetHeader: parts.Header()}
		check(id.Equals(entry.ID) && block.Height == int64(i+1) && block.ChainID == chain && prev.Equals(block.LastBlockID), "ID or ancestry")
		check(bytes.Equal(block.ValidatorsHash, set.Hash()) && bytes.Equal(block.NextValidatorsHash, set.Hash()), "set drift")
		docket.Must(set.VerifyCommit(chain, id, block.Height, &c))
		if i > 0 {
			docket.Must(set.VerifyCommit(chain, prev, block.Height-1, block.LastCommit))
		}
		packet, e := docket.Decode(block.Txs[0])
		docket.Must(e)
		check(packet.Base.Previous == docket.ID("previous", prev.ToProto()) && packet.Base.PreState == docket.Hex(block.AppHash) && int32(len(packet.Path)) <= c.Round, "creation context")
		ids[block.Height] = id
		prev = id
	}
	count, props := 0, 0
	for i, events := range x.Events {
		self := x.Genesis[i].Address
		for _, r := range events {
			id, ok := ids[r.H]
			if !ok {
				continue
			}
			switch r.Event {
			case "signed":
				var v types.Vote
				docket.Must(json.Unmarshal(r.Data, &v))
				idx, _ := set.GetByAddress(v.ValidatorAddress)
				check(v.Round == r.R && v.Height == r.H && v.ValidatorIndex == idx && self == docket.Hex(v.ValidatorAddress), "vote context")
				docket.Must(v.ValidateBasic())
				docket.Must(v.Verify(chain, members[self]))
				count++
			case "envelope":
				var a struct {
					Proposal types.Proposal
					Signer   string
				}
				docket.Must(json.Unmarshal(r.Data, &a))
				p := a.Proposal
				docket.Must(p.ValidateBasic())
				check(self == a.Signer && p.Round == r.R && p.Height == r.H && members[self].VerifySignature(types.ProposalSignBytes(chain, p.ToProto()), p.Signature), "invalid envelope")
				props++
			case "decision":
				var a struct{ Key string }
				docket.Must(json.Unmarshal(r.Data, &a))
				check(a.Key == docket.ID("block-id", id.ToProto()), "decision ID")
			}
		}
	}
	fmt.Println(string(docket.Encode(map[string]any{"file": filepath.Base(name), "commits": len(ids), "votes": count, "envelopes": props})))
}
func main() {
	if len(os.Args) < 2 {
		panic("audit <traces directory> ...")
	}
	for _, d := range os.Args[1:] {
		files, e := filepath.Glob(filepath.Join(d, "*.json.gz"))
		docket.Must(e)
		check(len(files) > 0, "empty directory")
		for _, name := range files {
			audit(name)
		}
	}
}
