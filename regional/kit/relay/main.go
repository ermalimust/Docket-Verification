// WAN5 transports only the fixed research interfaces. No remote endpoint may
// choose a destination. The native timeout path verifier is left in place.
package main

import (
	"bufio"
	"bytes"
	"context"
	"crypto/ed25519"
	"crypto/rand"
	"crypto/sha256"
	"crypto/tls"
	"crypto/x509"
	"crypto/x509/pkix"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"encoding/pem"
	"errors"
	"fmt"
	"io"
	"log"
	"math/big"
	"net"
	"net/http"
	"os"
	"regexp"
	"strconv"
	"strings"
	"sync"
	"time"
)

const (
	load  = 4
	n     = 5
	proof = "proof"
	rpc   = "rpc"
)

var (
	sessionName = regexp.MustCompile("^[0-9a-f]{32}$")
	pathRule    = regexp.MustCompile("^/proof/([1-9][0-9]{0,17})/(0|[1-9][0-9]{0,2})$")
)

func require(ok bool, why string) {
	if !ok {
		panic(why)
	}
}
func must(e error) {
	if e != nil {
		panic(e)
	}
}
func subject(id int, session string) string { return fmt.Sprintf("r%d.%s.docket.test", id, session) }
func fingerprint(raw []byte) string         { h := sha256.Sum256(raw); return hex.EncodeToString(h[:]) }

// One disposable, self-signed leaf for a single role and campaign. Trust
// anchors are exchanged over the authenticated management channel.
func issue(id int, session string, now time.Time) ([]byte, []byte) {
	require(id >= 0 && id < n && sessionName.MatchString(session), "identity")
	pub, key, e := ed25519.GenerateKey(rand.Reader)
	must(e)
	serial, e := rand.Int(rand.Reader, new(big.Int).Lsh(big.NewInt(1), 120))
	must(e)
	name := subject(id, session)
	c := &x509.Certificate{SerialNumber: serial.Add(serial, big.NewInt(1)), Subject: pkix.Name{CommonName: name},
		DNSNames: []string{name}, NotBefore: now.Add(-5 * time.Minute).UTC(), NotAfter: now.Add(24 * time.Hour).UTC(),
		BasicConstraintsValid: true, IsCA: false, KeyUsage: x509.KeyUsageDigitalSignature,
		ExtKeyUsage: []x509.ExtKeyUsage{x509.ExtKeyUsageClientAuth, x509.ExtKeyUsageServerAuth}}
	der, e := x509.CreateCertificate(rand.Reader, c, c, pub, key)
	must(e)
	pk, e := x509.MarshalPKCS8PrivateKey(key)
	must(e)
	return der, pem.EncodeToMemory(&pem.Block{Type: "PRIVATE KEY", Bytes: pk})
}

type Config struct {
	Mode, Session     string
	Self              int
	IPs, Certificates []string
	Timeout           bool
}
type Engine struct {
	C         Config
	cert      tls.Certificate
	peers     []*x509.Certificate
	metrics   *Metrics
	listeners []net.Listener
	servers   []*http.Server
	clients   []*http.Client
}

func New(c Config, key []byte) *Engine {
	require(len(c.IPs) == n && len(c.Certificates) == n && c.Self >= 0 && c.Self < n && sessionName.MatchString(c.Session), "membership")
	require(c.Mode == "local" || c.Mode == "private", "isolation mode")
	w := &Engine{C: c, metrics: newMetrics()}
	used := make(map[string]bool)
	for i, address := range c.IPs {
		ip := net.ParseIP(address)
		require(ip != nil && ip.To4() != nil && ip.String() == address && ((c.Mode == "local" && ip.IsLoopback()) || (c.Mode == "private" && ip.IsPrivate())) && !used[address], "unique private address")
		used[address] = true
		der, e := base64.StdEncoding.Strict().DecodeString(c.Certificates[i])
		must(e)
		peer, e := x509.ParseCertificate(der)
		must(e)
		require(!peer.IsCA && peer.Subject.CommonName == subject(i, c.Session) && len(peer.DNSNames) == 1 && peer.DNSNames[0] == subject(i, c.Session), "peer binding")
		must(peer.CheckSignature(peer.SignatureAlgorithm, peer.RawTBSCertificate, peer.Signature))
		require(time.Now().After(peer.NotBefore) && time.Now().Before(peer.NotAfter), "expired campaign")
		f := fingerprint(peer.RawSubjectPublicKeyInfo)
		require(!used[f], "key reuse")
		used[f] = true
		w.peers = append(w.peers, peer)
	}
	leaf := w.peers[c.Self]
	var e error
	w.cert, e = tls.X509KeyPair(pem.EncodeToMemory(&pem.Block{Type: "CERTIFICATE", Bytes: leaf.Raw}), key)
	must(e)
	return w
}
func (w *Engine) clientTLS(id int) *tls.Config {
	p := w.peers[id]
	roots := x509.NewCertPool()
	roots.AddCert(p)
	return &tls.Config{MinVersion: tls.VersionTLS13, RootCAs: roots, ServerName: subject(id, w.C.Session), Certificates: []tls.Certificate{w.cert},
		VerifyConnection: func(s tls.ConnectionState) error {
			if len(s.PeerCertificates) != 1 || !p.Equal(s.PeerCertificates[0]) {
				return errors.New("endpoint pin mismatch")
			}
			return nil
		}}
}
func (w *Engine) peer(c *x509.Certificate, kind string) int {
	for i, v := range w.peers {
		if i != w.C.Self && (i == load) == (kind == rpc) && v.Equal(c) {
			return i
		}
	}
	return -1
}
func (w *Engine) serverTLS(kind string) *tls.Config {
	pool := x509.NewCertPool()
	for i, p := range w.peers {
		if i != w.C.Self && (i == load) == (kind == rpc) {
			pool.AddCert(p)
		}
	}
	return &tls.Config{MinVersion: tls.VersionTLS13, Certificates: []tls.Certificate{w.cert}, ClientAuth: tls.RequireAndVerifyClientCert, ClientCAs: pool,
		SessionTicketsDisabled: true, VerifyConnection: func(s tls.ConnectionState) error {
			if len(s.PeerCertificates) != 1 || w.peer(s.PeerCertificates[0], kind) < 0 {
				return errors.New("unexpected role")
			}
			return nil
		}}
}
func (w *Engine) newClient(id int, limit time.Duration) *http.Client {
	d := &net.Dialer{Timeout: 2 * time.Second, KeepAlive: 15 * time.Second}
	tr := &http.Transport{Proxy: nil, DisableCompression: true, MaxConnsPerHost: 80, MaxIdleConnsPerHost: 64, IdleConnTimeout: 45 * time.Second, TLSHandshakeTimeout: 3 * time.Second}
	if id >= 0 {
		d.LocalAddr = &net.TCPAddr{IP: net.ParseIP(w.C.IPs[w.C.Self])}
		tr.TLSClientConfig = w.clientTLS(id)
	}
	tr.DialContext = d.DialContext
	c := &http.Client{Transport: tr, Timeout: limit, CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}
	w.clients = append(w.clients, c)
	return c
}

// Bounded proof request records link both sides by a one-use request ID. Payloads, private
// addresses and RPC request bodies are never logged here.
type Receipt struct {
	From, To              int
	Request, Path, Digest string
	Length                int
	Micros                int64
}

// Trace entries are for proof traffic only. They are observations from
// trusted lab agents, not additional protocol messages or authorizations.
type Exchange struct {
	Request, Side, Path, Outcome, Digest string
	From, To, Status, Length             int
	Micros                               int64
}

func reason(ctx context.Context, err error) string {
	if errors.Is(ctx.Err(), context.Canceled) || errors.Is(err, context.Canceled) {
		return "caller_closed"
	}
	var problem net.Error
	if errors.Is(err, context.DeadlineExceeded) || (errors.As(err, &problem) && problem.Timeout()) {
		return "timeout"
	}
	var op *net.OpError
	if errors.As(err, &op) && op.Op == "dial" {
		return "connect"
	}
	return "transport"
}

type Count struct{ Requests, Ok, Miss, Failed, Input, Output, TotalUS, MaxUS int64 }
type Metrics struct {
	mu          sync.Mutex
	ByRoute     map[string]Count
	ByMethod    map[string]Count
	Evidence    []Receipt
	Exchanges   []Exchange
	RPCFailures map[string]int
	Omitted     int
}

func newMetrics() *Metrics {
	return &Metrics{ByRoute: make(map[string]Count), ByMethod: make(map[string]Count), Evidence: []Receipt{}, Exchanges: []Exchange{}, RPCFailures: make(map[string]int)}
}
func (m *Metrics) record(side, kind string, from, to int, path string, in int, result []byte, status int, start time.Time, requestID, outcome string) {
	key := fmt.Sprintf("%s/%s/%d/%d", side, kind, from, to)
	elapsed := time.Since(start).Microseconds()
	m.mu.Lock()
	defer m.mu.Unlock()
	if kind == proof {
		if len(m.Exchanges) < 16384 {
			digest := ""
			if status == 200 {
				digest = fingerprint(result)
			}
			m.Exchanges = append(m.Exchanges, Exchange{Request: requestID, Side: side, Path: path, Outcome: outcome, Digest: digest, From: from, To: to, Status: status, Length: len(result), Micros: elapsed})
		} else {
			m.Omitted++
		}
	} else if status != 200 && status != 404 {
		m.RPCFailures[outcome]++
	}
	c := m.ByRoute[key]
	c.Requests++
	c.Input += int64(in)
	c.Output += int64(len(result))
	c.TotalUS += elapsed
	if elapsed > c.MaxUS {
		c.MaxUS = elapsed
	}
	if status == 200 {
		c.Ok++
		if kind == proof && side == "out" {
			if len(m.Evidence) < 4096 {
				m.Evidence = append(m.Evidence, Receipt{from, to, requestID, path, fingerprint(result), len(result), elapsed})
			} else {
				m.Omitted++
			}
		}
	} else if status == 404 {
		c.Miss++
	} else {
		c.Failed++
	}
	m.ByRoute[key] = c
	if kind == rpc {
		d := m.ByMethod[path]
		d.Requests++
		d.Input += int64(in)
		d.Output += int64(len(result))
		d.TotalUS += elapsed
		if elapsed > d.MaxUS {
			d.MaxUS = elapsed
		}
		if status == 200 {
			d.Ok++
		} else if status == 404 {
			d.Miss++
		} else {
			d.Failed++
		}
		m.ByMethod[path] = d
	}
}
func (m *Metrics) dump() []byte {
	m.mu.Lock()
	defer m.mu.Unlock()
	b, e := json.Marshal(m)
	must(e)
	return b
}
func check(r *http.Request, kind string, target int, raw []byte) bool {
	if r.URL.IsAbs() || r.URL.RawQuery != "" || r.URL.RawPath != "" || r.URL.ForceQuery || r.Header.Get("Upgrade") != "" || r.Header.Get("Content-Encoding") != "" {
		return false
	}
	if r.URL.Path == "/ready" && r.Method == "GET" && len(raw) == 0 {
		return true
	}
	if kind == proof {
		a := pathRule.FindStringSubmatch(r.URL.Path)
		if a == nil || r.Method != "GET" || len(raw) != 0 {
			return false
		}
		k, e := strconv.Atoi(a[2])
		return e == nil && k < 128
	}
	if r.Method != "POST" || r.URL.Path != "/" || len(raw) == 0 {
		return false
	}
	if !json.Valid(raw) {
		return false
	}
	dec := json.NewDecoder(bytes.NewReader(raw))
	t, e := dec.Token()
	if e != nil || t != json.Delim('{') {
		return false
	}
	fields := map[string]json.RawMessage{}
	for dec.More() {
		t, e := dec.Token()
		if e != nil {
			return false
		}
		s, ok := t.(string)
		if !ok || fields[s] != nil {
			return false
		}
		switch s {
		case "id", "jsonrpc", "method", "params":
		default:
			return false
		}
		var v json.RawMessage
		if dec.Decode(&v) != nil {
			return false
		}
		fields[s] = v
	}
	var method string
	if string(fields["jsonrpc"]) != "\"2.0\"" || json.Unmarshal(fields["method"], &method) != nil {
		return false
	}
	switch method {
	case "status", "block", "commit", "block_results", "blockchain", "validators", "net_info":
		return true
	case "broadcast_tx_sync":
		return target == 0
	}
	return false
}
func bind(kind string, i, j int) string {
	if kind == rpc {
		return fmt.Sprintf("127.0.0.%d:26657", 21+j)
	}
	return fmt.Sprintf("127.55.%d.%d:26659", i+1, j+1)
}
func backend(kind string, id int) string {
	if kind == rpc {
		return fmt.Sprintf("127.0.2.%d:26657", 21+id)
	}
	return fmt.Sprintf("127.0.0.%d:26659", 21+id)
}
func (w *Engine) tcp(kind string, id int) string {
	port := "27659"
	if kind == rpc {
		port = "27657"
	}
	return net.JoinHostPort(w.C.IPs[id], port)
}
func (w *Engine) handler(kind string, id int) http.Handler {
	side, origin, target := "out", "", id
	if id < 0 {
		side = "in"
		target = w.C.Self
		origin = "http://" + backend(kind, target)
	} else {
		origin = "https://" + w.tcp(kind, id)
	}
	max := int64(48 << 20)
	limit := 35 * time.Second
	if kind == proof {
		max = 16384
		limit = time.Second
	}
	client := w.newClient(id, limit)
	pool := make(chan struct{}, 96)
	return http.HandlerFunc(func(out http.ResponseWriter, r *http.Request) {
		from := w.C.Self
		start := time.Now()
		if id < 0 {
			if r.TLS == nil || len(r.TLS.PeerCertificates) != 1 {
				out.WriteHeader(403)
				return
			}
			from = w.peer(r.TLS.PeerCertificates[0], kind)
			addr, _, e := net.SplitHostPort(r.RemoteAddr)
			if from < 0 || e != nil || addr != w.C.IPs[from] || time.Now().After(r.TLS.PeerCertificates[0].NotAfter) {
				out.WriteHeader(403)
				return
			}
		}
		select {
		case pool <- struct{}{}:
			defer func() { <-pool }()
		default:
			out.WriteHeader(503)
			return
		}
		raw, e := io.ReadAll(io.LimitReader(r.Body, 65537))
		if e != nil || len(raw) > 65536 || !check(r, kind, target, raw) {
			out.WriteHeader(400)
			return
		}
		if r.URL.Path == "/ready" && id < 0 {
			out.Header().Set("Content-Type", "application/json")
			fmt.Fprintf(out, "%d", w.C.Self)
			return
		}
		req, e := http.NewRequestWithContext(r.Context(), r.Method, origin+r.URL.Path, bytes.NewReader(raw))
		if e != nil {
			out.WriteHeader(400)
			return
		}
		if r.Method == "POST" {
			req.Header.Set("Content-Type", "application/json")
		}
		requestID := ""
		if kind == proof && r.URL.Path != "/ready" {
			if id < 0 {
				requestID = r.Header.Get("X-Docket-Probe")
				if !sessionName.MatchString(requestID) {
					out.WriteHeader(400)
					return
				}
			} else {
				var nonce [16]byte
				if _, err := rand.Read(nonce[:]); err != nil {
					out.WriteHeader(503)
					return
				}
				requestID = hex.EncodeToString(nonce[:])
				req.Header.Set("X-Docket-Probe", requestID)
			}
		}
		code := 502
		var answer []byte
		outcome := "upstream_status"
		response, e := client.Do(req)
		if e != nil {
			outcome = reason(r.Context(), e)
		} else {
			body, er := io.ReadAll(io.LimitReader(response.Body, max+1))
			response.Body.Close()
			switch {
			case er != nil:
				outcome = reason(r.Context(), er)
			case int64(len(body)) > max:
				outcome = "oversized"
			case response.StatusCode == 200:
				code = 200
				answer = body
				outcome = "ok"
			case response.StatusCode == 404:
				code = 404
				answer = body
				outcome = "not_ready"
			}
		}
		if r.URL.Path != "/ready" {
			label := r.URL.Path
			if kind == rpc {
				var method struct{ Method string }
				if json.Unmarshal(raw, &method) != nil {
					out.WriteHeader(400)
					return
				}
				label = method.Method
			}
			w.metrics.record(side, kind, from, target, label, len(raw), answer, code, start, requestID, outcome)
		}
		out.Header().Set("Content-Type", "application/json")
		out.WriteHeader(code)
		if len(answer) > 0 {
			_, _ = out.Write(answer)
		}
	})
}
func (w *Engine) serve(kind string, id int) {
	addr := w.tcp(kind, w.C.Self)
	if id >= 0 {
		addr = bind(kind, w.C.Self, id)
	}
	ln, e := net.Listen("tcp4", addr)
	must(e)
	if id < 0 {
		ln = tls.NewListener(ln, w.serverTLS(kind))
	}
	srv := &http.Server{Handler: w.handler(kind, id), ReadHeaderTimeout: 4 * time.Second, ReadTimeout: 10 * time.Second, WriteTimeout: 40 * time.Second, IdleTimeout: 50 * time.Second, MaxHeaderBytes: 8192, ErrorLog: log.New(io.Discard, "", 0)}
	w.listeners = append(w.listeners, ln)
	w.servers = append(w.servers, srv)
}
func (w *Engine) start() {
	if w.C.Self < load {
		w.serve(rpc, -1)
		if w.C.Timeout {
			w.serve(proof, -1)
			for j := 0; j < load; j++ {
				if j != w.C.Self {
					w.serve(proof, j)
				}
			}
		}
	} else {
		for j := 0; j < load; j++ {
			w.serve(rpc, j)
		}
	}
	for i, s := range w.servers {
		go func(v *http.Server, l net.Listener) {
			if e := v.Serve(l); e != nil && e != http.ErrServerClosed {
				log.Fatal("transport listener failed")
			}
		}(s, w.listeners[i])
	}
}
func (w *Engine) close() {
	ctx, cancel := context.WithTimeout(context.Background(), 1500*time.Millisecond)
	defer cancel()
	for _, s := range w.servers {
		if s.Shutdown(ctx) != nil {
			s.Close()
		}
	}
	for _, c := range w.clients {
		c.CloseIdleConnections()
	}
}
func main() {
	if len(os.Args) == 4 && os.Args[1] == "issue" {
		id, e := strconv.Atoi(os.Args[2])
		must(e)
		der, key := issue(id, os.Args[3], time.Now())
		f, e := os.OpenFile("transport.pem", os.O_CREATE|os.O_EXCL|os.O_WRONLY, 0600)
		must(e)
		_, e = f.Write(key)
		must(e)
		must(f.Close())
		fmt.Println(base64.StdEncoding.EncodeToString(der))
		return
	}
	require(len(os.Args) == 2 && os.Args[1] == "start", "issue or start")
	raw, e := os.ReadFile("links.json")
	must(e)
	dec := json.NewDecoder(bytes.NewReader(raw))
	dec.DisallowUnknownFields()
	var c Config
	must(dec.Decode(&c))
	require(json.Valid(raw), "config")
	pk, e := os.ReadFile("transport.pem")
	must(e)
	w := New(c, pk)
	w.start()
	fmt.Println("listening")
	s := bufio.NewScanner(os.Stdin)
	for s.Scan() {
		switch strings.TrimSpace(s.Text()) {
		case "stats":
			fmt.Println(string(w.metrics.dump()))
		case "stop":
			w.close()
			fmt.Println(string(w.metrics.dump()))
			return
		default:
			panic("unsupported control")
		}
	}
	w.close()
}
