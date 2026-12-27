package main

import (
	"context"
	"encoding/json"
	"errors"
	"io"
	"net"
	"net/http"
	"net/http/httptest"
	"testing"
	"time"
)

// Exercise two real handlers and TLS connections. Only the test socket
// destinations use ephemeral loopback ports. This test uses a synthetic
// response, not a protocol proof, and never constitutes a consensus sample.
func TestSlowProofThenRecovery(t *testing.T) {
	cfg, keys := sample()
	cfg.Self = 0
	out := New(cfg, keys[0])
	cfg.Self = 1
	in := New(cfg, keys[1])
	defer in.close()
	defer out.close()
	canceled := make(chan struct{}, 1)
	upstream := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		switch r.URL.Path {
		case "/proof/5/0":
			select {
			case <-r.Context().Done():
				canceled <- struct{}{}
			case <-time.After(3 * time.Second):
				t.Error("cancellation failed to propagate")
			}
		case "/proof/6/1":
			w.WriteHeader(http.StatusNotFound)
		case "/proof/7/2":
			_, _ = io.WriteString(w, "test-payload")
		default:
			t.Error("unexpected request")
		}
	}))
	defer upstream.Close()

	// Preserve the source IP binding and peer certificate checks.
	redirect := func(w *Engine, addr net.Addr) {
		tr := w.clients[len(w.clients)-1].Transport.(*http.Transport)
		dial := tr.DialContext
		tr.DialContext = func(ctx context.Context, network, _ string) (net.Conn, error) {
			return dial(ctx, "tcp4", addr.String())
		}
	}
	peer := httptest.NewUnstartedServer(in.handler(proof, -1))
	redirect(in, upstream.Listener.Addr())
	peer.TLS = in.serverTLS(proof)
	peer.StartTLS()
	defer peer.Close()
	local := httptest.NewUnstartedServer(out.handler(proof, 1))
	redirect(out, peer.Listener.Addr())
	local.Start()
	defer local.Close()
	client := &http.Client{Transport: &http.Transport{Proxy: nil}, Timeout: 300 * time.Millisecond}
	defer client.CloseIdleConnections()
	get := func(path string, code int) string {
		r, err := client.Get(local.URL + path)
		if err != nil {
			t.Fatal(err)
		}
		defer r.Body.Close()
		data, err := io.ReadAll(r.Body)
		if err != nil || r.StatusCode != code {
			t.Fatal("response mismatch", r.StatusCode, err)
		}
		return string(data)
	}
	if get("/ready", 200) != "1" {
		t.Fatal("wrong peer")
	}
	if r, err := client.Get(local.URL + "/proof/5/0"); !errors.Is(err, context.DeadlineExceeded) {
		if r != nil {
			r.Body.Close()
		}
		t.Fatal("expected caller deadline", err)
	}
	select {
	case <-canceled:
	case <-time.After(2 * time.Second):
		t.Fatal("remote operation outlived caller")
	}
	get("/proof/6/1", 404)
	if get("/proof/7/2", 200) != "test-payload" {
		t.Fatal("subsequent response")
	}
	parse := func(w *Engine) (m *Metrics) {
		if err := json.Unmarshal(w.metrics.dump(), &m); err != nil {
			t.Fatal(err)
		}
		return
	}
	a, b := parse(out), parse(in)
	if len(a.Evidence) != 1 || len(b.Evidence) != 0 || len(a.Exchanges) != 3 || len(b.Exchanges) != 3 {
		t.Fatal("receipt accounting")
	}
	for _, pair := range [][2]string{{"/proof/5/0", "caller_closed"}, {"/proof/6/1", "not_ready"}, {"/proof/7/2", "ok"}} {
		find := func(m *Metrics) Exchange {
			for _, e := range m.Exchanges {
				if e.Path == pair[0] {
					return e
				}
			}
			t.Fatal("missing outcome for", pair[0])
			return Exchange{}
		}
		x, y := find(a), find(b)
		if x.Request == "" || x.Request != y.Request || x.Outcome != pair[1] || x.Outcome != y.Outcome || x.Digest != y.Digest {
			t.Fatal("outcome mismatch", x.Path, x.Outcome, y.Outcome)
		}
	}
}
