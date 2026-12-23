package main

import (
	"crypto/ed25519"
	cryptorand "crypto/rand"
	"encoding/json"
	"flag"
	"fmt"
	"os"
	"path/filepath"

	"accuchain/tdsc/cometbft/workpolicy"
)

func main() {
	if len(os.Args) < 2 {
		fatal("usage: policytool <keygen|issue|verify> [flags]")
	}
	switch os.Args[1] {
	case "keygen":
		keygen(os.Args[2:])
	case "issue":
		issue(os.Args[2:])
	case "verify":
		verify(os.Args[2:])
	default:
		fatal("unknown command %q", os.Args[1])
	}
}

func keygen(arguments []string) {
	flags := flag.NewFlagSet("keygen", flag.ExitOnError)
	outputDirectory := flags.String("out-dir", "", "output directory")
	_ = flags.Parse(arguments)
	if *outputDirectory == "" {
		fatal("--out-dir is required")
	}
	publicKey, privateKey, err := ed25519.GenerateKey(cryptorand.Reader)
	if err != nil {
		fatal("generate key: %v", err)
	}
	if err := os.MkdirAll(*outputDirectory, 0o700); err != nil {
		fatal("create output directory: %v", err)
	}
	keyFile := workpolicy.KeyFile{
		Schema:           workpolicy.KeySchema,
		PrivateKeyBase64: encode(privateKey),
		PublicKeyBase64:  encode(publicKey),
	}
	config := workpolicy.NewConfig(publicKey)
	writeJSON(filepath.Join(*outputDirectory, "policy-private.json"), keyFile, 0o600)
	writeJSON(filepath.Join(*outputDirectory, "policy-public.json"), config, 0o644)
	fmt.Println("POLICY_KEYGEN_PASS")
}

func issue(arguments []string) {
	flags := flag.NewFlagSet("issue", flag.ExitOnError)
	keyPath := flags.String("key", "", "policy private key file")
	artifactPath := flags.String("artifact", "", "artifact to verify")
	subject := flags.String("subject", "", "validator address in uppercase hex")
	taskID := flags.String("task-id", "", "stable verification task identifier")
	nonce := flags.String("nonce", "", "envelope nonce")
	sourceHeight := flags.Int64("source-height", 1, "first valid height")
	expiryHeight := flags.Int64("expiry-height", 1000000, "last valid height")
	chunkSize := flags.Int("chunk-size", workpolicy.DefaultChunkSize, "verification chunk size")
	outputPath := flags.String("out", "", "claim output path")
	_ = flags.Parse(arguments)
	if *keyPath == "" || *artifactPath == "" || *subject == "" || *taskID == "" || *nonce == "" || *outputPath == "" {
		fatal("--key, --artifact, --subject, --task-id, --nonce, and --out are required")
	}
	keyFile, privateKey, err := workpolicy.LoadKeyFile(*keyPath)
	if err != nil {
		fatal("load policy key: %v", err)
	}
	publicKey, err := decodePublicKey(keyFile.PublicKeyBase64)
	if err != nil {
		fatal("decode public key: %v", err)
	}
	config := workpolicy.NewConfig(publicKey)
	task, err := workpolicy.BuildTask(*artifactPath, *taskID, *chunkSize)
	if err != nil {
		fatal("verify artifact: %v", err)
	}
	claim, err := workpolicy.IssueClaim(config, privateKey, task, *subject, *nonce, *sourceHeight, *expiryHeight)
	if err != nil {
		fatal("issue claim: %v", err)
	}
	writeJSON(*outputPath, claim, 0o644)
	fmt.Printf("POLICY_ISSUE_PASS commitment=%s chunks=%d amount=%d\n", claim.Commitment, claim.Task.ChunkCount, claim.Amount)
}

func verify(arguments []string) {
	flags := flag.NewFlagSet("verify", flag.ExitOnError)
	configPath := flags.String("config", "", "public policy configuration")
	claimPath := flags.String("claim", "", "signed claim")
	height := flags.Int64("height", 1, "validation height")
	_ = flags.Parse(arguments)
	if *configPath == "" || *claimPath == "" {
		fatal("--config and --claim are required")
	}
	config, err := workpolicy.LoadConfig(*configPath)
	if err != nil {
		fatal("load config: %v", err)
	}
	raw, err := os.ReadFile(*claimPath)
	if err != nil {
		fatal("read claim: %v", err)
	}
	claim, err := workpolicy.DecodeClaim(raw)
	if err != nil {
		fatal("decode claim: %v", err)
	}
	if err := workpolicy.VerifyClaim(config, claim, *height); err != nil {
		fatal("verify claim: %v", err)
	}
	exactID, _ := workpolicy.ExactID(claim)
	fmt.Printf("POLICY_VERIFY_PASS exact_id=%s nullifier=%s\n", exactID, workpolicy.Nullifier(config, claim.Commitment))
}

func writeJSON(path string, value any, mode os.FileMode) {
	raw, err := json.MarshalIndent(value, "", "  ")
	if err != nil {
		fatal("encode JSON: %v", err)
	}
	if err := os.WriteFile(path, append(raw, '\n'), mode); err != nil {
		fatal("write %s: %v", path, err)
	}
}

func encode(value []byte) string {
	return workpolicy.EncodeBase64(value)
}

func decodePublicKey(value string) (ed25519.PublicKey, error) {
	return workpolicy.DecodePublicKey(value)
}

func fatal(format string, arguments ...any) {
	fmt.Fprintf(os.Stderr, format+"\n", arguments...)
	os.Exit(1)
}
