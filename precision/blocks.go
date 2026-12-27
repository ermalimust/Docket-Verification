// Independently rebuild serialized native blocks, including the part sets,
// from the compact timing records. There are no private or signing keys.
package main

import (
	"bytes"
	"compress/gzip"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"github.com/cometbft/cometbft/crypto/ed25519"
	cmtjson "github.com/cometbft/cometbft/libs/json"
	"github.com/cometbft/cometbft/types"
	"io"
	"os"
	"path/filepath"
	"strings"
)

func must(e error) {
	if e != nil {
		panic(e)
	}
}
func check(b bool, reason string) {
	if !b {
		panic(reason)
	}
}
func read(path string, x any) {
	f, e := os.Open(path)
	must(e)
	defer f.Close()
	g, e := gzip.NewReader(f)
	must(e)
	defer g.Close()
	data, e := io.ReadAll(io.LimitReader(g, 512<<20))
	must(e)
	must(json.Unmarshal(data, x))
}

type cell struct {
	First  int64
	Blocks []struct {
		Height                  int64
		Hash                    string
		Parts, Wire, Signatures json.RawMessage
		Round                   int32
		Path, Marker            []byte
		Users                   []int
		Bytes                   int
	}
}

func main() {
	check(len(os.Args) == 2, "folder argument")
	root := os.Args[1]
	files, e := filepath.Glob(filepath.Join(root, "input-*.json.gz"))
	must(e)
	check(len(files) > 0, "no repetitions")
	blocks, runs, signers := 0, 0, 0
	for _, p := range files {
		var x struct {
			Genesis []byte
			Inputs  [][]byte
		}
		read(p, &x)
		var g struct {
			Validators []struct {
				Address string
				Power   int64                  `json:"power,string"`
				Pub     struct{ Value []byte } `json:"pub_key"`
			}
			Chain string `json:"chain_id"`
		}
		must(json.Unmarshal(x.Genesis, &g))
		vs := []*types.Validator{}
		for _, m := range g.Validators {
			v := types.NewValidator(ed25519.PubKey(m.Pub.Value), m.Power)
			check(strings.EqualFold(hex.EncodeToString(v.Address), m.Address) && m.Power == 1, "authority")
			vs = append(vs, v)
		}
		set := types.NewValidatorSet(vs)
		check(set.Size() == len(g.Validators) && (set.Size() == 4 || set.Size() == 7 || set.Size() == 16), "fixed voting set")
		rep := strings.TrimSuffix(strings.TrimPrefix(filepath.Base(p), "input-"), ".json.gz")
		paths, e := filepath.Glob(filepath.Join(root, rep+"-*.json.gz"))
		must(e)
		for _, z := range paths {
			var d cell
			read(z, &d)
			var prev types.BlockID
			for i, a := range d.Blocks {
				var b types.Block
				must(cmtjson.Unmarshal(a.Wire, &b))
				check(len(b.Txs) == 0, "expected compact body")
				if len(a.Path) > 0 {
					b.Txs = append(b.Txs, a.Path)
				}
				for _, j := range a.Users {
					b.Txs = append(b.Txs, x.Inputs[j])
				}
				if len(a.Marker) > 0 {
					b.Txs = append(b.Txs, a.Marker)
				}
				must(b.ValidateBasic())
				parts, e := b.MakePartSet(types.BlockPartSizeBytes)
				must(e)
				id := types.BlockID{Hash: b.Hash(), PartSetHeader: parts.Header()}
				var head types.PartSetHeader
				must(cmtjson.Unmarshal(a.Parts, &head))
				check(a.Height == int64(i)+1 && a.Height == b.Height && a.Bytes == b.Size() && id.PartSetHeader.Equals(head) && strings.EqualFold(hex.EncodeToString(id.Hash), a.Hash), "block reconstruction")
				check(b.ChainID == g.Chain && bytes.Equal(b.ValidatorsHash, set.Hash()) && bytes.Equal(b.NextValidatorsHash, set.Hash()), "set drift")
				var sigs []types.CommitSig
				must(cmtjson.Unmarshal(a.Signatures, &sigs))
				c := &types.Commit{Height: a.Height, Round: a.Round, BlockID: id, Signatures: sigs}
				must(c.ValidateBasic())
				must(set.VerifyCommit(g.Chain, id, b.Height, c))
				for _, s := range sigs {
					if s.BlockIDFlag == types.BlockIDFlagCommit {
						signers++
					}
				}
				if i > 0 {
					check(b.LastBlockID.Equals(prev), "discontinuity")
				}
				if b.Height > 1 {
					must(set.VerifyCommit(g.Chain, b.LastBlockID, b.Height-1, b.LastCommit))
				} else {
					check(b.LastBlockID.IsZero(), "first block link")
				}
				prev = id
				blocks++
			}
			runs++
		}
	}
	check(blocks > 0, "empty")
	fmt.Printf("{\"runs\":%d,\"blocks\":%d,\"commit_signatures\":%d}\n", runs, blocks, signers)
}
