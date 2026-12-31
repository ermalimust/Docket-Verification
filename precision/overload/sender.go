// One instrument for the four local CometBFT arms. Run only in a
// newly created, isolated testnet. No RPC endpoint is accepted from input.
// Invocations are scheduled on the monotonic clock; dropped and late
// acknowledgments are retained. Never resend a transaction.
package main

import (
	"bufio"
	"bytes"
	"crypto/sha256"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"io"
	"net"
	"net/http"
	"os"
	"strconv"
	"sync"
	"time"
)

const endpoint = "http://127.0.0.21:26657/"
const lanes = 32
const drain = 25

func need(ok bool, msg string) {
	if !ok {
		panic(msg)
	}
}
func must(err error) {
	if err != nil {
		panic(err)
	}
}
func parse(s string) int          { n, e := strconv.Atoi(s); must(e); return n }
func h(data []byte) string        { d := sha256.Sum256(data); return hex.EncodeToString(d[:]) }
func stamp(start time.Time) int64 { return time.Since(start).Microseconds() }
func delay(t time.Time) {
	if gap := time.Until(t); gap > 0 {
		time.Sleep(gap)
	}
}
func encode(v any) []byte { a, e := json.Marshal(v); must(e); return a }
func rpc(method string, params map[string]string) []byte {
	return encode(map[string]any{"jsonrpc": "2.0", "id": 1, "method": method, "params": params})
}
func newClient() *http.Client {
	return &http.Client{Transport: &http.Transport{Proxy: nil, DisableCompression: true, MaxConnsPerHost: 1,
		DialContext: (&net.Dialer{Timeout: time.Second}).DialContext, MaxIdleConnsPerHost: 1, IdleConnTimeout: 60 * time.Second},
		Timeout: 6 * time.Second, CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}
}

type answer struct {
	Result json.RawMessage
	Error  *struct{ Code int }
}

func post(c *http.Client, req []byte, out any) int {
	r, e := c.Post(endpoint, "application/json", bytes.NewReader(req))
	if e != nil {
		return -1
	}
	b, e := io.ReadAll(io.LimitReader(r.Body, 48<<20))
	r.Body.Close()
	if e != nil || r.StatusCode != 200 {
		return -1
	}
	var a answer
	if json.Unmarshal(b, &a) != nil {
		return -1
	}
	if a.Error != nil {
		return -2
	}
	if len(a.Result) == 0 || string(a.Result) == "null" || json.Unmarshal(a.Result, out) != nil {
		return -1
	}
	return 0
}

var statusReq = rpc("status", map[string]string{})

func height(c *http.Client) int {
	var v struct {
		Sync struct {
			Height string `json:"latest_block_height"`
		} `json:"sync_info"`
	}
	if post(c, statusReq, &v) != 0 {
		return -1
	}
	return parse(v.Sync.Height)
}

type observed struct {
	Height       int
	Us           int64
	Hash, Author string
	Users        []int
	Path, Marker string
}
type archive struct {
	First        int
	StartUnixUs  int64
	Response     [][3]int64
	Blocks       []observed
	PollErrors   int
	EndUs        int64
	Digest       string
	Lanes        int
	DrainSeconds int
}

func main() {
	need(len(os.Args) == 6, "usage: sender input arm rate seconds output")
	arm := os.Args[2]
	rate, secs := parse(os.Args[3]), parse(os.Args[4])
	need(arm == "P" || arm == "A" || arm == "D" || arm == "T", "unknown arm")
	need(rate >= 0 && rate <= 16384 && secs >= 1 && secs <= 180 && rate*secs <= 196608, "local test range")
	n := rate * secs
	f, e := os.Open(os.Args[1])
	must(e)
	defer f.Close()
	scan := bufio.NewScanner(f)
	lookup := make(map[string]int, n)
	reqs := make([][]byte, n)
	digest := sha256.New()
	for j := 0; j < n; j++ {
		need(scan.Scan(), "short input")
		raw := scan.Bytes()
		need(len(raw) > 0 && len(raw) < 2048 && json.Valid(raw), "input")
		tx := base64.StdEncoding.EncodeToString(raw)
		_, ok := lookup[tx]
		need(!ok, "duplicate input")
		lookup[tx] = j
		digest.Write(raw)
		reqs[j] = rpc("broadcast_tx_sync", map[string]string{"tx": tx})
	}
	clients := make([]*http.Client, lanes)
	for j := 0; j < lanes; j++ {
		clients[j] = newClient()
		need(height(clients[j]) >= 6, "warm up")
	}
	poll := newClient()
	first := height(poll)
	need(first >= 6, "observer")
	v := archive{First: first, Response: make([][3]int64, n), Digest: hex.EncodeToString(digest.Sum(nil)), Lanes: lanes, DrainSeconds: drain}
	start := time.Now().Add(60 * time.Millisecond)
	v.StartUnixUs = start.UnixMicro()
	if os.Getenv("DOCKET_SYNC_WARMUP") == "1" {
		need(first == 6, "missing warmup alignment")
		start = time.Now().Add(200 * time.Millisecond)
		v.StartUnixUs = start.UnixMicro()
		must(os.WriteFile(os.Args[5]+".launch", []byte(strconv.FormatInt(v.StartUnixUs, 10)), 0600))
	}
	stop := start.Add(time.Duration(secs) * time.Second)
	cut := stop.Add(drain * time.Second)
	var wg sync.WaitGroup
	for j := 0; j < lanes; j++ {
		wg.Add(1)
		go func(lane int) {
			defer wg.Done()
			c := clients[lane]
			defer c.CloseIdleConnections()
			for i := lane; i < n; i += lanes {
				delay(start.Add(time.Duration(i) * time.Second / time.Duration(rate)))
				if !time.Now().Before(stop) {
					v.Response[i] = [3]int64{-1, -1, -3}
					continue
				}
				now := stamp(start)
				if now >= int64(secs)*1000000 {
					v.Response[i] = [3]int64{-1, -1, -3}
					continue
				}
				var reply struct {
					Code int
					Hash string
				}
				code := post(c, reqs[i], &reply)
				if code == 0 {
					need(reply.Code >= 0 && len(reply.Hash) > 0, "missing check result")
					code = reply.Code
				}
				v.Response[i] = [3]int64{now, stamp(start), int64(code)}
			}
		}(j)
	}
	delay(start)
	last := first
	seen := make([]bool, n)
	count := 0
	for time.Now().Before(cut) {
		upper := height(poll)
		if upper < 0 {
			v.PollErrors++
		}
		for i := last + 1; i <= upper; i++ {
			var b struct {
				ID    struct{ Hash string } `json:"block_id"`
				Block struct {
					Header struct {
						Height  string
						Address string `json:"proposer_address"`
					}
					Data struct{ Txs []string }
				}
			}
			if post(poll, rpc("block", map[string]string{"height": strconv.Itoa(i)}), &b) != 0 {
				v.PollErrors++
				break
			}
			ts := stamp(start)
			if ts > int64(secs+drain)*1000000 {
				break
			}
			need(parse(b.Block.Header.Height) == i && len(b.ID.Hash) == 64, "block identity")
			row := observed{Height: i, Us: ts, Hash: b.ID.Hash, Author: b.Block.Header.Address, Users: []int{}}
			txs := b.Block.Data.Txs
			if arm != "P" {
				need(len(txs) > 0, "absent marker")
				row.Marker = txs[len(txs)-1]
				txs = txs[:len(txs)-1]
			}
			if arm == "T" {
				need(len(txs) > 0, "absent path")
				row.Path = txs[0]
				txs = txs[1:]
			}
			for _, tx := range txs {
				index, ok := lookup[tx]
				need(ok && !seen[index], "foreign or repeated transaction")
				seen[index] = true
				row.Users = append(row.Users, index)
				count++
			}
			v.Blocks = append(v.Blocks, row)
			last = i
		}
		if !time.Now().Before(stop) && count == n {
			break
		}
		time.Sleep(10 * time.Millisecond)
	}
	v.EndUs = stamp(start)
	wg.Wait()
	w, e := os.OpenFile(os.Args[5], os.O_CREATE|os.O_EXCL|os.O_WRONLY, 0600)
	must(e)
	_, e = w.Write(encode(v))
	must(e)
	must(w.Close())
	fmt.Printf("offered %d, observed %d, blocks %d\n", n, count, last-first)
}
