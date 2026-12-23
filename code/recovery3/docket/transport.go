package docket

// Independent, read-only loopback transport for the experiment. Peers can
// supply bytes, never a trusted quorum count or an instruction to unlock.
import (
	"context"
	"errors"
	"fmt"
	"io"
	"net"
	"net/http"
	"os"
	"path/filepath"
	"sort"
	"strconv"
	"strings"
	"time"
)

type bundle struct {
	Vote  *Share
	Proof *QC
}

func name(dir, kind string, h int64, r int32) string {
	return filepath.Join(dir, fmt.Sprintf("%s-%d-%d.json", kind, h, r))
}
func publish(dir, kind string, h int64, r int32, obj any) error {
	f := name(dir, kind, h, r)
	raw := Encode(obj)
	if prev, e := os.ReadFile(f); e == nil {
		if string(prev) != string(raw) {
			return errors.New("conflicting immutable record")
		}
		return nil
	} else if !os.IsNotExist(e) {
		return e
	}
	return Atomic(f, raw)
}
func (v *Vault) Publish(body Body) error {
	a, e := v.Issue(body)
	if e != nil {
		return e
	}
	return publish(v.Dir, "share", body.Base.Height, body.Round, a)
}
func (v *Vault) SavePath(p Packet) error {
	h := p.Base.Height
	r := int32(len(p.Path))
	// An in-progress file left before the WAL transition may have a different
	// valid signer subset. Commit exactly the verified bytes preceding the WAL.
	if err := Atomic(name(v.Dir, "path", h, r), Encode(p)); err != nil {
		return err
	}
	for i, q := range p.Path {
		f := name(v.Dir, "cert", h, int32(i))
		if _, e := os.Stat(f); os.IsNotExist(e) {
			if e = Atomic(f, Encode(q)); e != nil {
				return e
			}
		}
	}
	return nil
}
func (v *Vault) ReadPath(h int64, r int32) (Packet, error) {
	b, e := os.ReadFile(name(v.Dir, "path", h, r))
	if e != nil {
		return Packet{}, e
	}
	return Decode(b)
}
func local(s string) bool {
	h, p, e := net.SplitHostPort(s)
	if e != nil || !net.ParseIP(h).IsLoopback() {
		return false
	}
	t, e := strconv.Atoi(p)
	return e == nil && t >= 1024 && t <= 65535
}
func (v *Vault) Serve(r Rules, quit <-chan struct{}) error {
	seen := map[string]bool{}
	for _, m := range r.Members {
		addr := v.Local.Peers[m.Address]
		if !local(addr) || seen[addr] {
			return errors.New("dedicated loopback endpoints required")
		}
		seen[addr] = true
	}
	if v.Local.Binding != v.Local.Peers[v.Local.Address] {
		return errors.New("binding mismatch")
	}
	ln, e := net.Listen("tcp", v.Local.Binding)
	if e != nil {
		return e
	}
	dir := v.Dir
	srv := &http.Server{ReadHeaderTimeout: time.Second, ReadTimeout: 2 * time.Second, WriteTimeout: time.Second, IdleTimeout: 2 * time.Second, MaxHeaderBytes: 4096}
	srv.Handler = http.HandlerFunc(func(w http.ResponseWriter, req *http.Request) {
		parts := strings.Split(req.URL.Path, "/")
		if req.Method != "GET" || len(parts) != 4 || parts[0] != "" || parts[1] != "proof" {
			http.NotFound(w, req)
			return
		}
		h, a := strconv.ParseInt(parts[2], 10, 64)
		j, b := strconv.ParseInt(parts[3], 10, 32)
		if a != nil || b != nil || h < 1 || j < 0 || j >= MaxRound {
			http.NotFound(w, req)
			return
		}
		v := readBundle(dir, h, int32(j))
		if v.Vote == nil && v.Proof == nil {
			http.NotFound(w, req)
			return
		}
		w.Header().Set("Content-Type", "application/json")
		_, _ = w.Write(Encode(v))
	})
	go func() { <-quit; _ = srv.Close() }()
	go func() {
		if err := srv.Serve(ln); err != nil && !errors.Is(err, http.ErrServerClosed) {
			Trace("listener-failure", 0, 0, "stopped")
		}
	}()
	return nil
}
func readBundle(dir string, h int64, r int32) bundle {
	var b bundle
	if data, e := os.ReadFile(name(dir, "share", h, r)); e == nil {
		var s Share
		if Canonical(data, &s) == nil {
			b.Vote = &s
		}
	}
	if data, e := os.ReadFile(name(dir, "cert", h, r)); e == nil {
		var q QC
		if Canonical(data, &q) == nil {
			b.Proof = &q
		}
	}
	return b
}

var client = &http.Client{Transport: &http.Transport{Proxy: nil, MaxIdleConnsPerHost: 2, DisableCompression: true}, Timeout: 300 * time.Millisecond,
	CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}

func get(ctx context.Context, endpoint string, h int64, r int32) bundle {
	if !local(endpoint) {
		return bundle{}
	}
	url := fmt.Sprintf("http://%s/proof/%d/%d", endpoint, h, r)
	req, e := http.NewRequestWithContext(ctx, "GET", url, nil)
	if e != nil {
		return bundle{}
	}
	resp, e := client.Do(req)
	if e != nil {
		return bundle{}
	}
	defer resp.Body.Close()
	if resp.StatusCode != 200 {
		return bundle{}
	}
	data, e := io.ReadAll(io.LimitReader(resp.Body, 16385))
	if e != nil || len(data) > 16384 {
		return bundle{}
	}
	var b bundle
	if Canonical(data, &b) != nil {
		return bundle{}
	}
	return b
}
func fetch(ctx context.Context, x Instance, body Body, dir string, l Local) (QC, bool) {
	ch := make(chan bundle, len(x.Rows))
	for _, m := range x.Config.Members {
		if l.Address == m.Address {
			ch <- readBundle(dir, x.Base.Height, body.Round)
			continue
		}
		go func(peer string) { ch <- get(ctx, peer, x.Base.Height, body.Round) }(l.Peers[m.Address])
	}
	q := QC{Body: body}
	seen := map[string]bool{}
	for range x.Rows {
		select {
		case <-ctx.Done():
			return QC{}, false
		case b := <-ch:
			if b.Proof != nil && x.VerifyQC(body, *b.Proof) == nil {
				return *b.Proof, true
			}
			if b.Vote != nil && !seen[b.Vote.Signer] && x.CheckVote(body, *b.Vote) {
				seen[b.Vote.Signer] = true
				q.Votes = append(q.Votes, *b.Vote)
				if len(q.Votes) == x.Config.Q() {
					sort.Slice(q.Votes, func(i, j int) bool { return q.Votes[i].Signer < q.Votes[j].Signer })
					return q, true
				}
			}
		}
	}
	return QC{}, false
}

// One worker per local target. The native receive loop remains free to
// process late precommits while no certificate is available.
func Fetch(ctx context.Context, x Instance, start Packet, target int32, dir string, l Local, ready chan<- Packet) {
	p := Packet{start.Base, append([]QC{}, start.Path...)}
	for len(p.Path) < int(target) {
		k, e := x.Replay(p)
		if e != nil {
			return
		}
		for {
			if ctx.Err() != nil {
				return
			}
			if q, ok := fetch(ctx, x, k.Timeout, dir, l); ok {
				p.Path = append(p.Path, q)
				break
			}
			select {
			case <-ctx.Done():
				return
			case <-time.After(35 * time.Millisecond):
			}
		}
	}
	select {
	case ready <- p:
	case <-ctx.Done():
	}
}
