// Provision *only* the disposable timeout identities. No native secret is read.
package main

import (
	"crypto/ed25519"
	"encoding/json"
	"fmt"
	"github.com/cometbft/cometbft/docket"
	"os"
	"path/filepath"
	"sort"
	"strconv"
)

func main() {
	if len(os.Args) != 3 {
		panic("keys <public-index.json> <new-dir>")
	}
	var index struct {
		Chain string
		Nodes []struct{ Address, Power, Host string }
	}
	b, e := os.ReadFile(os.Args[1])
	docket.Must(e)
	docket.Must(json.Unmarshal(b, &index))
	dir := os.Args[2]
	docket.Must(os.Mkdir(dir, 0700))
	r := docket.Rules{Version: docket.Version, Chain: index.Chain}
	keys := map[string]ed25519.PrivateKey{}
	peers := map[string]string{}
	for _, v := range index.Nodes {
		pub, key := docket.Generate()
		keys[v.Address] = key
		peers[v.Address] = v.Host
		n, err := strconv.ParseInt(v.Power, 10, 64)
		docket.Must(err)
		r.Members = append(r.Members, docket.Member{Address: v.Address, Power: n, Key: pub})
	}
	sort.Slice(r.Members, func(i, j int) bool { return r.Members[i].Address < r.Members[j].Address })
	docket.Must(r.Check())
	docket.Must(docket.Atomic(filepath.Join(dir, "rules.json"), docket.Encode(r)))
	for i, v := range index.Nodes {
		loc := docket.Local{Address: v.Address, Binding: v.Host, Peers: peers}
		docket.Must(docket.Init(filepath.Join(dir, fmt.Sprint(i)), r, loc, keys[v.Address]))
	}
}
