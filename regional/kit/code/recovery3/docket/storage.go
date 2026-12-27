package docket

import (
	"bytes"
	"crypto/ed25519"
	"crypto/rand"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"regexp"
	"sync"
	"time"
)

// Process-interruption model, one writer per local directory. No promise
// of stable directory metadata after a power loss or of rollback resistance.
func Atomic(name string, b []byte) error {
	f, e := os.CreateTemp(filepath.Dir(name), ".next-")
	if e != nil {
		return e
	}
	tmp := f.Name()
	defer os.Remove(tmp)
	if _, e = f.Write(b); e == nil {
		e = f.Sync()
	}
	if err := f.Close(); e == nil {
		e = err
	}
	if e != nil {
		return e
	}
	for j := 0; j < 6; j++ {
		if e = os.Rename(tmp, name); e == nil {
			break
		}
		time.Sleep(time.Duration(2<<j) * time.Millisecond)
	}
	if e != nil {
		return e
	}
	actual, e := os.ReadFile(name)
	if e != nil {
		return e
	}
	if !bytes.Equal(actual, b) {
		return errors.New("persistence readback failed")
	}
	return nil
}
func Must(err error) {
	if err != nil {
		panic(err)
	}
}

type Local struct {
	Address, Binding string
	Peers            map[string]string
}
type Intent struct {
	Kind                    string
	Height                  int64
	Round                   int32
	Lock, Valid             string
	LockRound, ValidRound   int32
	Proposer, Prefix, Block string
	POL                     int32
	Step                    int8
	Time                    int64
	Sign                    []byte
}
type Head struct {
	Epoch, Owner string
	Height       int64
	Base         Base
	Entries      []Intent
}
type Sealed struct {
	Head      Head
	Signature []byte
}
type Vault struct {
	Dir   string
	Local Local
	Key   ed25519.PrivateKey
	Log   Head
}

func (v *Vault) Save() error {
	s := Sealed{v.Log, ed25519.Sign(v.Key, Hash("sealed-intents", v.Log))}
	return Atomic(filepath.Join(v.Dir, "head.json"), Encode(s))
}
func Init(path string, r Rules, l Local, sk ed25519.PrivateKey) error {
	if err := os.Mkdir(path, 0700); err != nil {
		return err
	}
	if e := Atomic(filepath.Join(path, "timeout.key"), sk); e != nil {
		return e
	}
	if e := Atomic(filepath.Join(path, "local.json"), Encode(l)); e != nil {
		return e
	}
	v := Vault{path, l, sk, Head{Epoch: r.Epoch(), Owner: l.Address, Entries: []Intent{}}}
	return v.Save()
}
func Generate() ([]byte, ed25519.PrivateKey) {
	pk, sk, e := ed25519.GenerateKey(rand.Reader)
	Must(e)
	return pk, sk
}
func Open(dir, owner string, r Rules) (*Vault, error) {
	if dir == "" {
		return nil, errors.New("missing local directory")
	}
	v := &Vault{Dir: dir}
	get := func(name string) ([]byte, error) { return os.ReadFile(filepath.Join(dir, name)) }
	raw, e := get("local.json")
	if e != nil {
		return nil, e
	}
	if e = Canonical(raw, &v.Local); e != nil {
		return nil, e
	}
	key, e := get("timeout.key")
	if e != nil {
		return nil, e
	}
	m := r.Find(owner)
	if m == nil || v.Local.Address != owner || len(key) != ed25519.PrivateKeySize || !bytes.Equal(ed25519.NewKeyFromSeed(key[:ed25519.SeedSize]), key) || !bytes.Equal(key[ed25519.SeedSize:], m.Key) {
		return nil, errors.New("local identity mismatch")
	}
	v.Key = key
	raw, e = get("head.json")
	if e != nil {
		return nil, e
	}
	var seal Sealed
	if e = Canonical(raw, &seal); e != nil {
		return nil, e
	}
	if seal.Head.Epoch != r.Epoch() || seal.Head.Owner != owner || !ed25519.Verify(m.Key, Hash("sealed-intents", seal.Head), seal.Signature) {
		return nil, errors.New("intent seal mismatch")
	}
	v.Log = seal.Head
	return v, nil
}
func (v *Vault) Record(base Base, t Intent) error {
	if t.Height != base.Height || t.Height < v.Log.Height || v.Log.Epoch != base.Epoch {
		return errors.New("context regression")
	}
	if t.Height > v.Log.Height {
		v.Log.Height = t.Height
		v.Log.Base = base
		v.Log.Entries = []Intent{}
	}
	if v.Log.Base != base {
		return errors.New("inconsistent predecessor")
	}
	for _, e := range v.Log.Entries {
		if t.Round < e.Round {
			return errors.New("round regression")
		}
		if t.Kind == e.Kind && t.Round == e.Round && t.Step == e.Step {
			if bytes.Equal(Encode(e), Encode(t)) {
				return nil
			}
			return errors.New("different intent in a used slot")
		}
	}
	v.Log.Entries = append(v.Log.Entries, t)
	return v.Save()
}

// A timeout signature can only leave after its exact digest has been sealed.
func (v *Vault) Issue(b Body) (Share, error) {
	digest := Hash("timeout", b)
	if b.Base == v.Log.Base {
		for _, a := range v.Log.Entries {
			if a.Kind == "timeout" && a.Height == b.Base.Height && a.Round == b.Round && bytes.Equal(a.Sign, digest) {
				return Share{v.Log.Owner, ed25519.Sign(v.Key, digest)}, nil
			}
		}
	}
	return Share{}, errors.New("no matching durable timeout intent")
}

type GateSpec struct {
	Point, Action, ID string
	Height            int64
	Round             int32
}

var lab = sync.OnceValue(func() []GateSpec {
	dir := os.Getenv("DOCKET_LAB")
	if dir == "" {
		return nil
	}
	raw, e := os.ReadFile(filepath.Join(dir, "plan.json"))
	Must(e)
	var p []GateSpec
	Must(Canonical(raw, &p))
	return p
})
var safeID = regexp.MustCompile("^[a-zA-Z0-9-]+$")

func Gate(point string, h int64, r int32) bool {
	for _, g := range lab() {
		if g.Height != h || g.Point != point || g.Round != r {
			continue
		}
		if !safeID.MatchString(g.ID) {
			panic("bad test gate name")
		}
		base := filepath.Join(os.Getenv("DOCKET_LAB"), g.ID)
		if _, e := os.Stat(base + ".hit"); e == nil {
			return false
		}
		Must(Atomic(base+".hit", Encode(g)))
		if g.Action == "drop" {
			return true
		}
		if g.Action != "pause" {
			panic("bad gate action")
		}
		until := time.Now().Add(90 * time.Second)
		for time.Now().Before(until) {
			if _, e := os.Stat(base + ".release"); e == nil {
				return false
			}
			time.Sleep(10 * time.Millisecond)
		}
		panic("test gate expired")
	}
	return false
}

var output sync.Mutex

func Trace(event string, h int64, r int32, payload any) {
	dir := os.Getenv("DOCKET_LAB")
	if dir == "" {
		return
	}
	output.Lock()
	defer output.Unlock()
	f, e := os.OpenFile(filepath.Join(dir, "events.ndjson"), os.O_APPEND|os.O_CREATE|os.O_WRONLY, 0600)
	Must(e)
	_, e = fmt.Fprintln(f, string(Encode(map[string]any{"event": event, "h": h, "r": r, "data": payload})))
	Must(e)
	Must(f.Close())
}
func LabEnabled() bool { return len(lab()) > 0 }
func Hold(point string, h int64, r int32) bool {
	for _, g := range lab() {
		if g.Height == h && g.Round == r && g.Action == "defer" && g.Point == point {
			return true
		}
	}
	return false
}
