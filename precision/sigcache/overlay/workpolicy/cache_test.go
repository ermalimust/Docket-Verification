package workpolicy

import (
	"crypto/ed25519"
	"os"
	"strings"
	"sync"
	"testing"
)

func TestPositiveOnly(t *testing.T) {
	pub, sk, _ := ed25519.GenerateKey(nil)
	cfg := NewConfig(pub)
	f := t.TempDir() + "/task"
	if e := os.WriteFile(f, []byte("test inputs"), 0600); e != nil {
		t.Fatal(e)
	}
	job, e := BuildTask(f, "job", 3)
	if e != nil {
		t.Fatal(e)
	}
	sign := func(n string) SignedClaim {
		s, e := IssueClaim(cfg, sk, job, testSubject, n, 2, 5)
		if e != nil {
			t.Fatal(e)
		}
		return s
	}
	a, b := sign("one"), sign("two")
	memo := NewSignatureCache(1, true)
	ch := func(c Config, x SignedClaim, h int64, valid bool) {
		e := VerifyWithCache(c, x, h, memo, Check)
		if (e == nil) != valid || (VerifyClaim(c, x, h) == nil) != valid {
			t.Fatal(e)
		}
	}
	ch(cfg, a, 2, true)
	ch(cfg, a, 5, true)
	ch(cfg, a, 1, false)
	ch(cfg, a, 6, false)
	alt := cfg
	alt.ReplayDomain = "other"
	ch(alt, a, 2, false)
	alt = cfg
	alt.PolicyID = "other"
	ch(alt, a, 2, false)
	pk2, _, _ := ed25519.GenerateKey(nil)
	ch(NewConfig(pk2), a, 2, false)
	bad := a
	bad.Signature = b.Signature
	ch(cfg, bad, 2, false)
	ch(cfg, bad, 2, false)
	bad = a
	bad.Nonce = "other"
	ch(cfg, bad, 2, false)
	if z := memo.Snapshot(); z.Check.Invalid != 4 || z.Check.Hits != 1 || z.Entries != 1 || z.Evictions != 0 {
		t.Fatal(z)
	}
	ch(cfg, a, 3, true)
	ch(cfg, b, 3, true)
	ch(cfg, a, 3, true)
	if z := memo.Snapshot(); z.Check.Hits != 2 || z.Evictions != 2 {
		t.Fatal(z)
	}
	large := sign(strings.Repeat("x", 1200))
	ch(cfg, large, 2, true)
	ch(cfg, large, 3, true)
	if z := memo.Snapshot(); z.Check.Bypass != 2 || z.Evictions != 2 {
		t.Fatal(z)
	}
	cold := NewSignatureCache(0, true)
	for i := 0; i < 2; i++ {
		if e := VerifyWithCache(cfg, a, 3, cold, Final); e != nil {
			t.Fatal(e)
		}
	}
	if z := cold.Snapshot(); z.Entries != 0 || z.Final.Hits != 0 || z.Final.Calls != 2 {
		t.Fatal(z)
	}
	var wait sync.WaitGroup
	for range 8 {
		wait.Add(1)
		go func() {
			defer wait.Done()
			for range 128 {
				if e := VerifyWithCache(cfg, a, 3, memo, Check); e != nil {
					t.Error(e)
				}
			}
		}()
	}
	wait.Wait()
	if z := memo.Snapshot(); z.Check.Hits != 1026 || z.Entries != 1 {
		t.Fatal(z)
	}
}
