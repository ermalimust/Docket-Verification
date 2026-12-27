// Package docket implements the fixed-epoch timeout rule used in the T experiment.
// It has no access to native private keys, set updates, locks or voting power setters.
package docket

import (
	"bytes"
	"context"
	"crypto/ed25519"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"math"
	"os"
	"sort"
	"sync"
)

const Version = "docket-timeout-v1"
const MaxRound = 128
const MaxProof = 1 << 20

type Member struct {
	Address string
	Power   int64
	Key     []byte
}
type Rules struct {
	Version, Chain string
	Members        []Member
}
type Row struct {
	Address          string
	Weight, Priority int64
}
type Base struct {
	Version, Chain, Epoch string
	Height                int64
	Previous              string // full BlockID digest, never the local SeenCommit
	PreState, Schedule    string
}
type Body struct {
	Base                     Base
	Round, Cycle, Slot       int32
	Proposer, Reason, Prefix string
}
type Share struct {
	Signer    string
	Signature []byte
}
type QC struct {
	Body  Body
	Votes []Share
}
type Packet struct {
	Base Base
	Path []QC
}
type Pick struct {
	Leader, Root string
	Rows         []Row
	Timeout      Body
}
type Instance struct {
	Config Rules
	Base   Base
	Rows   []Row
}

func Encode(x any) []byte {
	b, e := json.Marshal(x)
	if e != nil {
		panic(e)
	}
	return b
}
func Hash(domain string, x any) []byte {
	s := sha256.New()
	s.Write([]byte(Version + "/" + domain + "\x00"))
	s.Write(Encode(x))
	return s.Sum(nil)
}
func Hex(b []byte) string            { return fmt.Sprintf("%X", b) }
func ID(domain string, x any) string { return Hex(Hash(domain, x)) }
func Canonical(b []byte, x any) error {
	dec := json.NewDecoder(bytes.NewReader(b))
	dec.DisallowUnknownFields()
	if e := dec.Decode(x); e != nil {
		return e
	}
	if !bytes.Equal(b, Encode(x)) {
		return errors.New("non-canonical value")
	}
	return nil
}
func ValidHex(s string, n int) bool {
	b, e := hex.DecodeString(s)
	return e == nil && len(b) == n && s == Hex(b)
}
func (r Rules) Epoch() string { return ID("epoch", r) }
func (r Rules) Q() int        { return (2*len(r.Members))/3 + 1 }
func (r Rules) Check() error {
	n := len(r.Members)
	if r.Version != Version || len(r.Chain) < 1 || len(r.Chain) > 50 || n < 4 || n > 16 || n%3 != 1 {
		return errors.New("fixed 3f+1 test epoch required")
	}
	seen := map[string]bool{}
	for i, m := range r.Members {
		if !ValidHex(m.Address, 20) || i > 0 && r.Members[i-1].Address >= m.Address || m.Power < 1 || m.Power != r.Members[0].Power || len(m.Key) != ed25519.PublicKeySize || seen[string(m.Key)] {
			return errors.New("invalid authority or timeout key")
		}
		seen[string(m.Key)] = true
	}
	return nil
}
func (r Rules) Find(a string) *Member {
	i := sort.Search(len(r.Members), func(i int) bool { return r.Members[i].Address >= a })
	if i < len(r.Members) && r.Members[i].Address == a {
		return &r.Members[i]
	}
	return nil
}

var Profile string
var Active = sync.OnceValue(func() *Rules {
	path := os.Getenv("DOCKET_RULES")
	if path == "" {
		if Profile == "T" {
			panic("T requires DOCKET_RULES")
		}
		return nil
	}
	raw, e := os.ReadFile(path)
	if e != nil {
		panic(e)
	}
	var r Rules
	if e = Canonical(raw, &r); e != nil {
		panic(e)
	}
	if e = r.Check(); e != nil {
		panic(e)
	}
	return &r
})

func New(r Rules, h int64, previous string, appHash []byte, rows []Row) (Instance, error) {
	var z Instance
	if e := r.Check(); e != nil {
		return z, e
	}
	if h < 1 || !ValidHex(previous, 32) || len(appHash) != 32 || len(rows) != len(r.Members) {
		return z, errors.New("wrong predecessor")
	}
	for i, x := range rows {
		if r.Members[i].Address != x.Address || x.Weight < 1 || x.Weight > 65 {
			return z, errors.New("wrong scheduler projection")
		}
	}
	b := Base{Version, r.Chain, r.Epoch(), h, previous, Hex(appHash), ID("rows", rows)}
	return Instance{r, b, append([]Row{}, rows...)}, nil
}
func (x Instance) Empty() Packet { return Packet{x.Base, []QC{}} }
func (x Instance) CheckVote(body Body, v Share) bool {
	m := x.Config.Find(v.Signer)
	return m != nil && ed25519.Verify(m.Key, Hash("timeout", body), v.Signature)
}
func (x Instance) VerifyQC(expected Body, q QC) error {
	if expected != q.Body || len(q.Votes) < x.Config.Q() || len(q.Votes) > len(x.Rows) {
		return errors.New("wrong timeout body or quorum")
	}
	last := ""
	for _, v := range q.Votes {
		if v.Signer <= last || !x.CheckVote(expected, v) {
			return errors.New("invalid or unordered timeout vote")
		}
		last = v.Signer
	}
	return nil
}

// Advance adds all frozen weights, excludes only from argmax and charges
// the entire sum. Rows are strictly ordered by address, including ties.
func Advance(rows []Row, excluded map[string]bool) (string, error) {
	var sum int64
	best := -1
	for j := range rows {
		p := &rows[j]
		if p.Weight <= 0 || sum > math.MaxInt64-p.Weight || p.Priority > math.MaxInt64-p.Weight {
			return "", errors.New("priority overflow")
		}
		sum += p.Weight
		p.Priority += p.Weight
		if !excluded[p.Address] && (best < 0 || p.Priority > rows[best].Priority) {
			best = j
		}
	}
	if best < 0 || rows[best].Priority < math.MinInt64+sum {
		return "", errors.New("empty choice or debit overflow")
	}
	rows[best].Priority -= sum
	return rows[best].Address, nil
}
func (x Instance) Replay(p Packet) (Pick, error) {
	var z Pick
	if p.Base != x.Base || p.Path == nil || len(p.Path) > MaxRound {
		return z, errors.New("bad predecessor or path length")
	}
	rows := append([]Row{}, x.Rows...)
	n := len(rows)
	digests := []string{}
	exclude := map[string]bool{}
	for j := 0; j <= len(p.Path); j++ {
		if len(exclude) == n {
			clear(exclude)
		}
		a, e := Advance(rows, exclude)
		if e != nil {
			return z, e
		}
		root := ID("prefix", digests)
		body := Body{x.Base, int32(j), int32(j / n), int32(j % n), a, "precommit-wait-elapsed", root}
		if j == len(p.Path) {
			return Pick{a, root, rows, body}, nil
		}
		if e = x.VerifyQC(body, p.Path[j]); e != nil {
			return z, e
		}
		exclude[a] = true
		digests = append(digests, ID("timeout", body))
	}
	panic("unreachable")
}
func Decode(b []byte) (Packet, error) {
	var p Packet
	if len(b) == 0 || len(b) > MaxProof {
		return p, errors.New("missing or oversized packet")
	}
	e := Canonical(b, &p)
	return p, e
}
func (x Instance) Author(raw []byte, address string) (Pick, error) {
	p, e := Decode(raw)
	if e != nil {
		return Pick{}, e
	}
	k, e := x.Replay(p)
	if e == nil && k.Leader != address {
		e = errors.New("wrong creation proposer")
	}
	return k, e
}

type key struct{}

// Only the engine's local construction path supplies this value.
// A remote validator checks the encoded first transaction from scratch.
func WithPacket(c context.Context, p Packet) context.Context {
	return context.WithValue(c, key{}, Encode(p))
}
func Prepend(c context.Context, txs [][]byte) [][]byte {
	if b, ok := c.Value(key{}).([]byte); ok {
		return append([][]byte{b}, txs...)
	}
	return txs
}
