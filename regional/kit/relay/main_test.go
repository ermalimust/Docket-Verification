package main

import (
	"bytes"
	"context"
	"crypto/tls"
	"encoding/base64"
	"encoding/json"
	"errors"
	"io"
	"log"
	"net"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"
)

func sample() (Config, [][]byte) {
	c := Config{Mode: "local", Session: strings.Repeat("0", 32), Timeout: true, IPs: []string{"127.0.0.1", "127.0.0.2", "127.0.0.3", "127.0.0.4", "127.0.0.5"}}
	var keys [][]byte
	for i := 0; i < n; i++ {
		der, key := issue(i, c.Session, time.Now())
		c.Certificates = append(c.Certificates, base64.StdEncoding.EncodeToString(der))
		keys = append(keys, key)
	}
	return c, keys
}
func TestMembership(t *testing.T) {
	for _, which := range []string{"duplicate", "public", "cross-mode", "swapped", "session", "wrong-key", "expiry", "reused-leaf", "wrong-size"} {
		t.Run(which, func(t *testing.T) {
			c, keys := sample()
			switch which {
			case "duplicate":
				c.IPs[1] = c.IPs[2]
			case "public":
				c.Mode = "private"
				c.IPs = []string{"10.0.0.1", "10.0.0.2", "10.0.0.3", "10.0.0.4", "192.0.2.2"}
			case "cross-mode":
				c.Mode = "private"
			case "swapped":
				c.Certificates[0], c.Certificates[1] = c.Certificates[1], c.Certificates[0]
			case "session":
				c.Session = strings.Repeat("1", 32)
			case "wrong-key":
				keys[0] = keys[1]
			case "expiry":
				der, _ := issue(2, c.Session, time.Now().Add(-26*time.Hour))
				c.Certificates[2] = base64.StdEncoding.EncodeToString(der)
			case "reused-leaf":
				c.Certificates[1] = c.Certificates[0]
			case "wrong-size":
				c.IPs = c.IPs[:4]
			}
			defer func() {
				if recover() == nil {
					t.Fatal("accepted invalid configuration")
				}
			}()
			New(c, keys[0])
		})
	}
}
func TestMutual(t *testing.T) {
	c, keys := sample()
	w := make([]*Engine, n)
	for i := range w {
		c.Self = i
		w[i] = New(c, keys[i])
	}
	for _, v := range []struct {
		name, kind  string
		client, pin int
		good        bool
	}{
		{"validator", proof, 0, 1, true}, {"loadgen", rpc, 4, 1, true}, {"loadgen-for-proof", proof, 4, 1, false},
		{"validator-for-rpc", rpc, 0, 1, false}, {"self", proof, 1, 1, false}, {"wrong-destination", proof, 0, 2, false},
		{"missing-client", proof, 0, 1, false}, {"other-session", proof, 0, 1, false}, {"same-name-different-peer", proof, 0, 1, false}} {
		t.Run(v.name, func(t *testing.T) {
			srv := httptest.NewUnstartedServer(http.HandlerFunc(func(r http.ResponseWriter, q *http.Request) { r.WriteHeader(200) }))
			srv.Config.ErrorLog = log.New(io.Discard, "", 0)
			srv.TLS = w[1].serverTLS(v.kind)
			srv.StartTLS()
			defer srv.Close()
			cl := w[v.client].clientTLS(v.pin)
			switch v.name {
			case "missing-client":
				cl.Certificates = nil
			case "other-session", "same-name-different-peer":
				session := c.Session
				if v.name == "other-session" {
					session = strings.Repeat("d", 32)
				}
				c2, k2 := sample()
				if v.name == "other-session" {
					c2.Session = session
					for i := range k2 {
						d, k := issue(i, session, time.Now())
						c2.Certificates[i] = base64.StdEncoding.EncodeToString(d)
						k2[i] = k
					}
				}
				cl.Certificates = []tls.Certificate{New(c2, k2[0]).cert}
			}
			client := &http.Client{Transport: &http.Transport{TLSClientConfig: cl}, Timeout: 2 * time.Second}
			defer client.CloseIdleConnections()
			resp, err := client.Get(srv.URL)
			if err == nil {
				defer resp.Body.Close()
				if resp.TLS.Version != tls.VersionTLS13 {
					t.Fatal("TLS version")
				}
			}
			if (err == nil) != v.good {
				t.Fatalf("result %v", err)
			}
		})
	}
}
func TestPeerIP(t *testing.T) {
	c, k := sample()
	v := New(c, k[0])
	h := v.handler(proof, -1)
	for _, match := range []bool{true, false} {
		req := httptest.NewRequest("GET", "/ready", nil)
		req.TLS = &tls.ConnectionState{PeerCertificates: v.peers[1:2]}
		req.RemoteAddr = "127.0.0.3:3001"
		if match {
			req.RemoteAddr = "127.0.0.2:3001"
		}
		rec := httptest.NewRecorder()
		h.ServeHTTP(rec, req)
		if (rec.Code == 200) != match {
			t.Fatal("source IP pin")
		}
	}
}
func TestAllowlist(t *testing.T) {
	for _, v := range []struct {
		kind, verb, url, body string
		id                    int
		ok                    bool
	}{
		{proof, "GET", "/proof/5/0", "", 2, true}, {proof, "GET", "/proof/5/127", "", 3, true},
		{proof, "GET", "/proof/5/128", "", 3, false}, {proof, "GET", "/proof/0/1", "", 3, false},
		{proof, "GET", "/proof/5/1?x=1", "", 0, false}, {proof, "POST", "/proof/5/0", "", 1, false},
		{proof, "GET", "/proof/%35/0", "", 1, false}, {proof, "GET", "/other", "", 1, false},
		{rpc, "POST", "/", "{\"jsonrpc\":\"2.0\",\"id\":1,\"method\":\"status\"}", 1, true},
		{rpc, "POST", "/", "{\"jsonrpc\":\"2.0\",\"method\":\"broadcast_tx_sync\"}", 1, false},
		{rpc, "POST", "/", "{\"jsonrpc\":\"2.0\",\"method\":\"broadcast_tx_sync\"}", 0, true},
		{rpc, "POST", "/", "{\"jsonrpc\":\"2.0\",\"method\":\"unlisted\"}", 0, false},
		{rpc, "POST", "/", "{\"jsonrpc\":\"2.0\",\"method\":\"unlisted\",\"method\":\"status\"}", 0, false},
		{rpc, "POST", "/", "[{\"jsonrpc\":\"2.0\",\"method\":\"status\"}]", 0, false},
		{rpc, "POST", "/", "{\"jsonrpc\":\"2.0\",\"method\":\"status\",\"extra\":null}", 0, false},
	} {
		req := httptest.NewRequest(v.verb, v.url, nil)
		if check(req, v.kind, v.id, []byte(v.body)) != v.ok {
			t.Fatalf("route %+v", v)
		}
	}
}
func TestReceipt(t *testing.T) {
	m := newMetrics()
	for _, s := range []int{200, 404, 502} {
		m.record("out", proof, 1, 2, "/proof/5/0", 0, []byte("proof-answer"), s, time.Now(), strings.Repeat("a", 32), map[int]string{200: "ok", 404: "not_ready", 502: "connect"}[s])
	}
	data := m.dump()
	if !json.Valid(data) || bytes.Contains(data, []byte("proof-answer")) || len(m.Evidence) != 1 || m.Evidence[0].Digest != fingerprint([]byte("proof-answer")) {
		t.Fatal("receipt")
	}
	count := m.ByRoute["out/proof/1/2"]
	if count.Ok != 1 || count.Failed != 1 || count.Miss != 1 || count.Requests != 3 {
		t.Fatal("counters")
	}
}

func TestRPCAccounting(t *testing.T) {
	m := newMetrics()
	for _, method := range []string{"status", "broadcast_tx_sync", "block"} {
		m.record("out", rpc, 4, 0, method, 45, []byte("answer"), 200, time.Now(), "", "ok")
	}
	if len(m.ByMethod) != 3 || m.ByMethod["broadcast_tx_sync"].Ok != 1 || m.ByRoute["out/rpc/4/0"].Requests != 3 || len(m.Evidence) != 0 {
		t.Fatal("RPC phase tracking")
	}
}

func TestOutcome(t *testing.T) {
	ctx, stop := context.WithCancel(context.Background())
	dial := &net.OpError{Op: "dial", Err: errors.New("unavailable")}
	if reason(ctx, dial) != "connect" || reason(ctx, context.DeadlineExceeded) != "timeout" || reason(ctx, io.ErrUnexpectedEOF) != "transport" {
		t.Fatal("transport cause")
	}
	stop()
	if reason(ctx, dial) != "caller_closed" {
		t.Fatal("context cancellation precedence")
	}
}
func TestPairedReceipt(t *testing.T) {
	id := strings.Repeat("f", 32)
	a := newMetrics()
	b := newMetrics()
	body := []byte("verified-later")
	a.record("out", proof, 1, 2, "/proof/5/0", 0, body, 200, time.Now(), id, "ok")
	b.record("in", proof, 1, 2, "/proof/5/0", 0, body, 200, time.Now(), id, "ok")
	if a.Exchanges[0].Request != b.Exchanges[0].Request || a.Evidence[0].Request != id || a.Exchanges[0].Digest != b.Exchanges[0].Digest || len(b.Evidence) > 0 {
		t.Fatal("link")
	}
	if bytes.Contains(a.dump(), body) || bytes.Contains(b.dump(), body) {
		t.Fatal("body in log")
	}
}
