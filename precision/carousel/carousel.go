// Experiment for fixed committees of seven equal voters, initial height one.
// Cohen et al., FC 2022, Algorithm 2 (f=2), on CometBFT 0.39.3.
// No change to the block format, vote threshold, lock or timeout rules.
package consensus

import (
	"bytes"
	"encoding/json"
	"github.com/cometbft/cometbft/types"
	"os"
	"sort"
)

type carouselHead struct {
	author int
	slot   int64
}
type carouselTrace struct {
	H         int64  `json:"h"`
	R         int32  `json:"r"`
	Slot      int64  `json:"slot"`
	Mode      string `json:"mode"`
	Endorsers []int  `json:"endorsers"`
	Removed   []int  `json:"removed"`
	At        int64  `json:"at"`
	Pool      []int  `json:"pool"`
	Leader    int    `json:"leader"`
}
type carouselState struct {
	past []carouselHead
	last carouselTrace
}

// All indices refer to the validator set (equal-power address order).
// order contains those indices sorted by raw public key. "at" is the
// ancestor round after walking back over f distinct authors.
func carouselSelect(past []carouselHead, r int32, order, endorsers []int) carouselTrace {
	n := len(order)
	if n != 7 || r < 0 {
		panic("expected a seven-member fixture")
	}
	h := len(past) + 1
	var parent int64
	if h > 1 {
		parent = past[h-2].slot
	}
	t := carouselTrace{H: int64(h), R: r, Slot: parent + 1 + int64(r), Endorsers: endorsers}
	if h == 1 || parent != t.Slot-1 {
		t.Mode = "rr"
		t.Pool = order
		t.Leader = order[t.Slot%int64(n)]
		return t
	}
	t.Mode = "endorsers"
	active := make(map[int]bool)
	for _, i := range endorsers {
		active[i] = true
	}
	if len(active) < 5 {
		panic("missing parent quorum")
	}
	recent := make(map[int]bool)
	i := len(past) - 1
	for ; i >= 0 && len(recent) < 2; i-- {
		a := past[i].author
		if !recent[a] {
			t.Removed = append(t.Removed, a)
		}
		recent[a] = true
	}
	if i >= 0 {
		t.At = past[i].slot
	}
	for _, v := range order {
		if active[v] && !recent[v] {
			t.Pool = append(t.Pool, v)
		}
	}
	t.Leader = t.Pool[t.At%int64(len(t.Pool))]
	return t
}

// Called under the consensus state lock, including when a proposal arrives
// before enterNewRound. Freeze the local view on its first use for (h,r).
func (cs *State) carouselChoice(h int64, r int32, vs *types.ValidatorSet) *types.Validator {
	c := &cs.carouselLab
	if h < 1 || vs.Size() != 7 || vs.TotalVotingPower() != 7 {
		panic("invalid experimental committee")
	}
	if c.last.H == h && c.last.R == r {
		return vs.Validators[c.last.Leader]
	}
	for k := int64(len(c.past) + 1); k < h; k++ {
		m := cs.blockStore.LoadBlockMeta(k)
		if m == nil {
			panic("missing author history")
		}
		ix, _ := vs.GetByAddress(m.Header.ProposerAddress)
		if ix < 0 {
			panic("author not in fixture")
		}
		var round int32
		if k == h-1 {
			if !m.BlockID.Equals(cs.state.LastBlockID) {
				panic("different head")
			}
			round = cs.LastCommit.GetRound()
		} else {
			round = cs.blockStore.LoadBlockCommit(k).Round
		}
		var prev int64
		if k > 1 {
			prev = c.past[k-2].slot
		}
		c.past = append(c.past, carouselHead{int(ix), prev + 1 + int64(round)})
	}
	if int64(len(c.past)) != h-1 {
		panic("height regression")
	}
	var order, endorsers []int
	for i := range vs.Validators {
		order = append(order, i)
	}
	sort.Slice(order, func(i, j int) bool {
		return bytes.Compare(vs.Validators[order[i]].PubKey.Bytes(), vs.Validators[order[j]].PubKey.Bytes()) < 0
	})
	if h > 1 && r == 0 {
		id, ok := cs.LastCommit.TwoThirdsMajority()
		if !ok || !id.Equals(cs.state.LastBlockID) {
			panic("parent quorum mismatch")
		}
		for i, v := range vs.Validators {
			vote := cs.LastCommit.GetByIndex(int32(i))
			if vote != nil && vote.BlockID.Equals(id) && bytes.Equal(vote.ValidatorAddress, v.Address) {
				endorsers = append(endorsers, i)
			}
		}
	}
	c.last = carouselSelect(c.past, r, order, endorsers)
	if name := os.Getenv("CAROUSEL_LOG"); name != "" && h <= 41 {
		f, err := os.OpenFile(name, os.O_APPEND|os.O_CREATE|os.O_WRONLY, 0600)
		if err != nil {
			panic(err)
		}
		if err = json.NewEncoder(f).Encode(c.last); err != nil {
			panic(err)
		}
		if err = f.Close(); err != nil {
			panic(err)
		}
	}
	return vs.Validators[c.last.Leader]
}
