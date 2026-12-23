package workpolicy

import (
	"crypto/ed25519"
	cryptorand "crypto/rand"
	"encoding/json"
	"os"
	"path/filepath"
	"testing"
)

const testSubject = "00112233445566778899AABBCCDDEEFF00112233"

func TestArtifactClaimVerificationAndReplayIdentifiers(t *testing.T) {
	t.Parallel()
	publicKey, privateKey, err := ed25519.GenerateKey(cryptorand.Reader)
	if err != nil {
		t.Fatal(err)
	}
	config := NewConfig(publicKey)
	artifactPath := filepath.Join(t.TempDir(), "release-manifest.txt")
	artifact := []byte("release=v1\ncomponent=consensus\ndigest=verified\n")
	if err := os.WriteFile(artifactPath, artifact, 0o600); err != nil {
		t.Fatal(err)
	}
	task, err := BuildTask(artifactPath, "release-v1-integrity", 8)
	if err != nil {
		t.Fatal(err)
	}
	if task.ChunkCount != 6 {
		t.Fatalf("chunk count = %d, want 6", task.ChunkCount)
	}
	claimA, err := IssueClaim(config, privateKey, task, testSubject, "envelope-a", 1, 20)
	if err != nil {
		t.Fatal(err)
	}
	if err := VerifyClaim(config, claimA, 7); err != nil {
		t.Fatalf("valid claim rejected: %v", err)
	}
	claimB, err := IssueClaim(config, privateKey, task, testSubject, "envelope-b", 1, 20)
	if err != nil {
		t.Fatal(err)
	}
	idA, _ := ExactID(claimA)
	idB, _ := ExactID(claimB)
	if idA == idB {
		t.Fatal("distinct envelopes must have distinct exact IDs")
	}
	if Nullifier(config, claimA.Commitment) != Nullifier(config, claimB.Commitment) {
		t.Fatal("semantically identical work must share one nullifier")
	}
}

func TestArtifactClaimRejectsTamperingExpiryAndUnknownFields(t *testing.T) {
	t.Parallel()
	publicKey, privateKey, err := ed25519.GenerateKey(cryptorand.Reader)
	if err != nil {
		t.Fatal(err)
	}
	config := NewConfig(publicKey)
	artifactPath := filepath.Join(t.TempDir(), "artifact.bin")
	if err := os.WriteFile(artifactPath, []byte("concrete useful work fixture"), 0o600); err != nil {
		t.Fatal(err)
	}
	task, err := BuildTask(artifactPath, "fixture-integrity", 4)
	if err != nil {
		t.Fatal(err)
	}
	claim, err := IssueClaim(config, privateKey, task, testSubject, "nonce", 2, 5)
	if err != nil {
		t.Fatal(err)
	}
	if err := VerifyClaim(config, claim, 6); err == nil {
		t.Fatal("expired claim accepted")
	}
	claim.Amount++
	if err := VerifyClaim(config, claim, 3); err == nil {
		t.Fatal("tampered claim accepted")
	}
	raw, err := json.Marshal(claim)
	if err != nil {
		t.Fatal(err)
	}
	raw[len(raw)-1] = ','
	raw = append(raw, []byte(`"unknown":true}`)...)
	if _, err := DecodeClaim(raw); err == nil {
		t.Fatal("claim with unknown field accepted")
	}
}

func TestDecodeClaimRejectsDuplicateKeysAtEveryObjectDepth(t *testing.T) {
	t.Parallel()
	tests := []struct {
		name string
		raw  string
	}{
		{name: "top-level", raw: `{"schema":"first","schema":"second"}`},
		{name: "nested", raw: `{"task":{"task_id":"first","task_id":"second"}}`},
		{name: "escaped-equivalent", raw: `{"schema":"first","\u0073chema":"second"}`},
		{name: "array-object", raw: `[{"value":1,"value":2}]`},
	}
	for _, test := range tests {
		test := test
		t.Run(test.name, func(t *testing.T) {
			t.Parallel()
			if err := rejectDuplicateJSONKeys([]byte(test.raw)); err == nil {
				t.Fatal("duplicate JSON key accepted")
			}
		})
	}
	if _, err := DecodeClaim([]byte(tests[0].raw)); err == nil {
		t.Fatal("DecodeClaim accepted a duplicate top-level key")
	}
}

func TestDuplicateKeyCheckIsScopedPerObject(t *testing.T) {
	t.Parallel()
	raw := []byte(`{"left":{"value":1},"right":{"value":2}}`)
	if err := rejectDuplicateJSONKeys(raw); err != nil {
		t.Fatalf("same key in distinct object scopes rejected: %v", err)
	}
}

func TestIssueClaimRejectsWrongPrivateKey(t *testing.T) {
	t.Parallel()
	publicKey, _, _ := ed25519.GenerateKey(cryptorand.Reader)
	_, wrongPrivateKey, _ := ed25519.GenerateKey(cryptorand.Reader)
	config := NewConfig(publicKey)
	task := Task{
		TaskID:          "synthetic",
		ArtifactSHA256:  "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA",
		ChunkSize:       1,
		ChunkCount:      1,
		MerkleRoot:      "BBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBB",
		VerifierVersion: VerifierVersion,
	}
	if _, err := IssueClaim(config, wrongPrivateKey, task, testSubject, "nonce", 1, 2); err == nil {
		t.Fatal("mismatched private key accepted")
	}
}

func TestPolicyContextIdentifiersAreDelimiterSafe(t *testing.T) {
	t.Parallel()
	publicKey, _, err := ed25519.GenerateKey(cryptorand.Reader)
	if err != nil {
		t.Fatal(err)
	}
	for _, invalid := range []string{"", "-starts-with-punctuation", "contains space", "contains\x00delimiter"} {
		config := NewConfig(publicKey)
		config.PolicyID = invalid
		if _, err := config.PublicKey(); err == nil {
			t.Fatalf("invalid policy identifier accepted: %q", invalid)
		}
		config = NewConfig(publicKey)
		config.ReplayDomain = invalid
		if _, err := config.PublicKey(); err == nil {
			t.Fatalf("invalid replay domain accepted: %q", invalid)
		}
	}
}
