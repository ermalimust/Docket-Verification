package workpolicy

import (
	"crypto/ed25519"
	"sync"
	"time"
)

// A private FIFO of successful Ed25519 predicates. Full string equality
// compares the exact canonical signed bytes (including domain, policy ID
// and verifier version). The signature and public key are fixed width.
// Nothing here is a decision about job eligibility, duplicates or state.
const MaxEntries = 32768
const maxSignedBytes = 1024

type verification struct {
	public    [ed25519.PublicKeySize]byte
	signature [ed25519.SignatureSize]byte
	message   string
}
type Counts struct {
	Calls, Hits, Invalid, Bypass, Nanos uint64
}
type Stats struct {
	Check, Prepare, Process, Final Counts
	Capacity, Entries              int
	Evictions                      uint64
}
type SignatureCache struct {
	mu      sync.Mutex
	fifo    []verification
	index   map[verification]struct{}
	cursor  int
	stats   Stats
	measure bool
}

type Phase uint8

const (
	Check Phase = iota
	Prepare
	Process
	Final
)

func NewSignatureCache(capacity int, measure bool) *SignatureCache {
	if capacity < 0 || capacity > MaxEntries {
		panic("signature cache capacity out of bounds")
	}
	c := &SignatureCache{measure: measure}
	c.stats.Capacity = capacity
	if capacity > 0 {
		c.fifo = make([]verification, 0, capacity)
		c.index = make(map[verification]struct{}, capacity)
	}
	return c
}
func (c *SignatureCache) Snapshot() Stats {
	c.mu.Lock()
	defer c.mu.Unlock()
	return c.stats
}
func (c *SignatureCache) verify(key ed25519.PublicKey, message, sig []byte, phase Phase) bool {
	if c == nil {
		return ed25519.Verify(key, message, sig)
	}
	c.mu.Lock()
	defer c.mu.Unlock()
	var begin time.Time
	if c.measure {
		begin = time.Now()
	}
	use := cap(c.fifo) > 0 && len(message) <= maxSignedBytes
	var entry verification
	var hit bool
	if use {
		entry = verification{[32]byte(key), [64]byte(sig), string(message)}
		_, hit = c.index[entry]
	}
	valid := hit || ed25519.Verify(key, message, sig)
	if use && valid && !hit {
		if len(c.fifo) < cap(c.fifo) {
			c.fifo = append(c.fifo, entry)
		} else {
			delete(c.index, c.fifo[c.cursor])
			c.fifo[c.cursor] = entry
			c.cursor = (c.cursor + 1) % cap(c.fifo)
			c.stats.Evictions++
		}
		c.index[entry] = struct{}{}
		c.stats.Entries = len(c.index)
	}
	if c.measure {
		p := [4]*Counts{&c.stats.Check, &c.stats.Prepare, &c.stats.Process, &c.stats.Final}[phase]
		p.Calls++
		if hit {
			p.Hits++
		}
		if !valid {
			p.Invalid++
		}
		if !use {
			p.Bypass++
		}
		p.Nanos += uint64(time.Since(begin).Nanoseconds())
	}
	return valid
}
