package workpolicy

import (
	"bytes"
	"crypto/ed25519"
	"crypto/sha256"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"strings"
)

const (
	ClaimSchema      = "accuchain-artifact-work-claim-1"
	KeySchema        = "accuchain-artifact-policy-key-1"
	ConfigSchema     = "accuchain-artifact-policy-config-1"
	VerifierVersion  = "sha256-chunk-merkle-v1"
	DefaultPolicyID  = "software-artifact-integrity-v1"
	DefaultDomain    = "release-artifact-verification"
	DefaultChunkSize = 256
	MaxAmount        = int64(16)
)

type Task struct {
	TaskID          string `json:"task_id"`
	ArtifactSHA256  string `json:"artifact_sha256"`
	ChunkSize       int    `json:"chunk_size"`
	ChunkCount      int    `json:"chunk_count"`
	MerkleRoot      string `json:"merkle_root"`
	VerifierVersion string `json:"verifier_version"`
}

type UnsignedClaim struct {
	Schema       string `json:"schema"`
	Subject      string `json:"subject"`
	PolicyID     string `json:"policy_id"`
	ReplayDomain string `json:"replay_domain"`
	Task         Task   `json:"task"`
	Amount       int64  `json:"amount"`
	SourceHeight int64  `json:"source_height"`
	ExpiryHeight int64  `json:"expiry_height"`
	Nonce        string `json:"nonce"`
	Commitment   string `json:"commitment"`
}

type SignedClaim struct {
	UnsignedClaim
	Signature string `json:"signature"`
}

type KeyFile struct {
	Schema           string `json:"schema"`
	PrivateKeyBase64 string `json:"private_key_base64"`
	PublicKeyBase64  string `json:"public_key_base64"`
}

type Config struct {
	Schema          string `json:"schema"`
	PolicyID        string `json:"policy_id"`
	ReplayDomain    string `json:"replay_domain"`
	VerifierVersion string `json:"verifier_version"`
	PublicKeyBase64 string `json:"public_key_base64"`
}

func NewConfig(publicKey ed25519.PublicKey) Config {
	return Config{
		Schema:          ConfigSchema,
		PolicyID:        DefaultPolicyID,
		ReplayDomain:    DefaultDomain,
		VerifierVersion: VerifierVersion,
		PublicKeyBase64: base64.StdEncoding.EncodeToString(publicKey),
	}
}

func EncodeBase64(value []byte) string {
	return base64.StdEncoding.EncodeToString(value)
}

func DecodePublicKey(value string) (ed25519.PublicKey, error) {
	raw, err := base64.StdEncoding.Strict().DecodeString(value)
	if err != nil || len(raw) != ed25519.PublicKeySize {
		return nil, errors.New("invalid policy public key")
	}
	return ed25519.PublicKey(raw), nil
}

func (config Config) PublicKey() (ed25519.PublicKey, error) {
	if config.Schema != ConfigSchema || !isContextID(config.PolicyID) || !isContextID(config.ReplayDomain) || config.VerifierVersion != VerifierVersion {
		return nil, errors.New("invalid artifact-verification policy configuration")
	}
	return DecodePublicKey(config.PublicKeyBase64)
}

func LoadConfig(path string) (Config, error) {
	var config Config
	if err := strictJSONFile(path, &config); err != nil {
		return config, err
	}
	_, err := config.PublicKey()
	return config, err
}

func LoadKeyFile(path string) (KeyFile, ed25519.PrivateKey, error) {
	var keyFile KeyFile
	if err := strictJSONFile(path, &keyFile); err != nil {
		return keyFile, nil, err
	}
	if keyFile.Schema != KeySchema {
		return keyFile, nil, errors.New("unsupported policy key schema")
	}
	raw, err := base64.StdEncoding.Strict().DecodeString(keyFile.PrivateKeyBase64)
	if err != nil || len(raw) != ed25519.PrivateKeySize {
		return keyFile, nil, errors.New("invalid policy private key")
	}
	privateKey := ed25519.PrivateKey(raw)
	if base64.StdEncoding.EncodeToString(privateKey.Public().(ed25519.PublicKey)) != keyFile.PublicKeyBase64 {
		return keyFile, nil, errors.New("policy key pair does not match")
	}
	return keyFile, privateKey, nil
}

func BuildTask(path, taskID string, chunkSize int) (Task, error) {
	if taskID == "" || chunkSize <= 0 || chunkSize > 1<<20 {
		return Task{}, errors.New("invalid task ID or chunk size")
	}
	artifact, err := os.ReadFile(path)
	if err != nil {
		return Task{}, err
	}
	if len(artifact) == 0 {
		return Task{}, errors.New("artifact is empty")
	}
	artifactDigest := sha256.Sum256(artifact)
	leaves := make([][]byte, 0, (len(artifact)+chunkSize-1)/chunkSize)
	for offset := 0; offset < len(artifact); offset += chunkSize {
		end := min(offset+chunkSize, len(artifact))
		leafInput := append([]byte{0}, artifact[offset:end]...)
		leaf := sha256.Sum256(leafInput)
		leaves = append(leaves, append([]byte(nil), leaf[:]...))
	}
	root := merkleRoot(leaves)
	return Task{
		TaskID:          taskID,
		ArtifactSHA256:  strings.ToUpper(hex.EncodeToString(artifactDigest[:])),
		ChunkSize:       chunkSize,
		ChunkCount:      len(leaves),
		MerkleRoot:      strings.ToUpper(hex.EncodeToString(root)),
		VerifierVersion: VerifierVersion,
	}, nil
}

func merkleRoot(nodes [][]byte) []byte {
	for len(nodes) > 1 {
		next := make([][]byte, 0, (len(nodes)+1)/2)
		for index := 0; index < len(nodes); index += 2 {
			left := nodes[index]
			right := left
			if index+1 < len(nodes) {
				right = nodes[index+1]
			}
			input := make([]byte, 1, 1+len(left)+len(right))
			input[0] = 1
			input = append(input, left...)
			input = append(input, right...)
			digest := sha256.Sum256(input)
			next = append(next, append([]byte(nil), digest[:]...))
		}
		nodes = next
	}
	return nodes[0]
}

func Commitment(config Config, task Task) (string, error) {
	if task.VerifierVersion != config.VerifierVersion || task.TaskID == "" || task.ChunkCount <= 0 || task.ChunkSize <= 0 {
		return "", errors.New("task does not match configured verifier")
	}
	if !isUpperHex(task.ArtifactSHA256, sha256.Size) || !isUpperHex(task.MerkleRoot, sha256.Size) {
		return "", errors.New("task digests are not canonical SHA-256 values")
	}
	canonical, err := json.Marshal(struct {
		Domain   string `json:"domain"`
		PolicyID string `json:"policy_id"`
		Task     Task   `json:"task"`
	}{config.ReplayDomain, config.PolicyID, task})
	if err != nil {
		return "", err
	}
	digest := sha256.Sum256(append([]byte("accuchain-artifact-commitment-v1\x00"), canonical...))
	return strings.ToUpper(hex.EncodeToString(digest[:])), nil
}

func IssueClaim(
	config Config,
	privateKey ed25519.PrivateKey,
	task Task,
	subject, nonce string,
	sourceHeight, expiryHeight int64,
) (SignedClaim, error) {
	publicKey, err := config.PublicKey()
	if err != nil {
		return SignedClaim{}, err
	}
	if len(privateKey) != ed25519.PrivateKeySize || !bytes.Equal(privateKey.Public().(ed25519.PublicKey), publicKey) {
		return SignedClaim{}, errors.New("policy private key does not match configuration")
	}
	if !isUpperHex(strings.ToUpper(subject), 20) || strings.ToUpper(subject) != subject || nonce == "" {
		return SignedClaim{}, errors.New("claim subject or nonce is malformed")
	}
	if sourceHeight <= 0 || expiryHeight < sourceHeight {
		return SignedClaim{}, errors.New("claim validity interval is malformed")
	}
	commitment, err := Commitment(config, task)
	if err != nil {
		return SignedClaim{}, err
	}
	amount := min(int64(task.ChunkCount), MaxAmount)
	unsigned := UnsignedClaim{
		Schema:       ClaimSchema,
		Subject:      strings.ToUpper(subject),
		PolicyID:     config.PolicyID,
		ReplayDomain: config.ReplayDomain,
		Task:         task,
		Amount:       amount,
		SourceHeight: sourceHeight,
		ExpiryHeight: expiryHeight,
		Nonce:        nonce,
		Commitment:   commitment,
	}
	message, err := json.Marshal(unsigned)
	if err != nil {
		return SignedClaim{}, err
	}
	return SignedClaim{
		UnsignedClaim: unsigned,
		Signature:     base64.StdEncoding.EncodeToString(ed25519.Sign(privateKey, message)),
	}, nil
}

func DecodeClaim(raw []byte) (SignedClaim, error) {
	var claim SignedClaim
	if err := rejectDuplicateJSONKeys(raw); err != nil {
		return claim, err
	}
	decoder := json.NewDecoder(bytes.NewReader(raw))
	decoder.DisallowUnknownFields()
	if err := decoder.Decode(&claim); err != nil {
		return claim, err
	}
	if err := requireEOF(decoder); err != nil {
		return claim, err
	}
	return claim, nil
}

func VerifyClaim(config Config, claim SignedClaim, height int64) error {
	return VerifyWithCache(config, claim, height, nil, Check)
}

// VerifyWithCache always revalidates context, interval, commitment and amount.
func VerifyWithCache(config Config, claim SignedClaim, height int64, cache *SignatureCache, phase Phase) error {
	publicKey, err := config.PublicKey()
	if err != nil {
		return err
	}
	if claim.Schema != ClaimSchema || claim.PolicyID != config.PolicyID || claim.ReplayDomain != config.ReplayDomain {
		return errors.New("claim policy context does not match configuration")
	}
	if !isUpperHex(claim.Subject, 20) || claim.Nonce == "" {
		return errors.New("claim subject or nonce is malformed")
	}
	if height < claim.SourceHeight || height > claim.ExpiryHeight || claim.SourceHeight <= 0 || claim.ExpiryHeight < claim.SourceHeight {
		return errors.New("claim is outside its validity interval")
	}
	commitment, err := Commitment(config, claim.Task)
	if err != nil || commitment != claim.Commitment {
		return errors.New("claim commitment does not match verified task")
	}
	expectedAmount := min(int64(claim.Task.ChunkCount), MaxAmount)
	if claim.Amount != expectedAmount || claim.Amount <= 0 {
		return errors.New("claim amount does not match verified chunk count")
	}
	signature, err := base64.StdEncoding.Strict().DecodeString(claim.Signature)
	if err != nil || len(signature) != ed25519.SignatureSize {
		return errors.New("claim signature is malformed")
	}
	message, err := json.Marshal(claim.UnsignedClaim)
	if err != nil {
		return err
	}
	if !cache.verify(publicKey, message, signature, phase) {
		return errors.New("claim policy signature is invalid")
	}
	return nil
}

func ExactID(claim SignedClaim) (string, error) {
	message, err := json.Marshal(claim.UnsignedClaim)
	if err != nil {
		return "", err
	}
	digest := sha256.Sum256(append([]byte("accuchain-exact-work-id-v1\x00"), message...))
	return strings.ToUpper(hex.EncodeToString(digest[:])), nil
}

func Nullifier(config Config, commitment string) string {
	input := []byte("accuchain-semantic-nullifier-v1\x00" + config.PolicyID + "\x00" + config.ReplayDomain + "\x00" + commitment)
	digest := sha256.Sum256(input)
	return strings.ToUpper(hex.EncodeToString(digest[:]))
}

func isUpperHex(value string, byteLength int) bool {
	if value != strings.ToUpper(value) || len(value) != byteLength*2 {
		return false
	}
	decoded, err := hex.DecodeString(value)
	return err == nil && len(decoded) == byteLength
}

// isContextID makes the fixed-order NUL-delimited nullifier encoding injective
// over its policy and replay-domain fields. These identifiers are configuration
// data, not free-form claim payloads.
func isContextID(value string) bool {
	if len(value) == 0 || len(value) > 64 {
		return false
	}
	for index, char := range value {
		alphaNumeric := char >= 'A' && char <= 'Z' || char >= 'a' && char <= 'z' || char >= '0' && char <= '9'
		if index == 0 && !alphaNumeric {
			return false
		}
		if !alphaNumeric && char != '.' && char != '_' && char != ':' && char != '-' {
			return false
		}
	}
	return true
}

func strictJSONFile(path string, target any) error {
	raw, err := os.ReadFile(path)
	if err != nil {
		return err
	}
	if err := rejectDuplicateJSONKeys(raw); err != nil {
		return fmt.Errorf("decode %s: %w", path, err)
	}
	decoder := json.NewDecoder(bytes.NewReader(raw))
	decoder.DisallowUnknownFields()
	if err := decoder.Decode(target); err != nil {
		return fmt.Errorf("decode %s: %w", path, err)
	}
	return requireEOF(decoder)
}

// rejectDuplicateJSONKeys checks every object scope before typed decoding.
// encoding/json otherwise accepts duplicate members and keeps the last value,
// which would violate the claim contract's canonical-object requirement.
func rejectDuplicateJSONKeys(raw []byte) error {
	decoder := json.NewDecoder(bytes.NewReader(raw))
	decoder.UseNumber()
	if err := scanJSONValue(decoder); err != nil {
		return err
	}
	return requireEOF(decoder)
}

func scanJSONValue(decoder *json.Decoder) error {
	token, err := decoder.Token()
	if err != nil {
		return err
	}
	delimiter, composite := token.(json.Delim)
	if !composite {
		return nil
	}

	switch delimiter {
	case '{':
		seen := make(map[string]struct{})
		for decoder.More() {
			keyToken, err := decoder.Token()
			if err != nil {
				return err
			}
			key, ok := keyToken.(string)
			if !ok {
				return errors.New("JSON object member name is not a string")
			}
			if _, duplicate := seen[key]; duplicate {
				return fmt.Errorf("duplicate JSON key %q", key)
			}
			seen[key] = struct{}{}
			if err := scanJSONValue(decoder); err != nil {
				return err
			}
		}
		closing, err := decoder.Token()
		if err != nil {
			return err
		}
		if closing != json.Delim('}') {
			return errors.New("JSON object is not closed")
		}
	case '[':
		for decoder.More() {
			if err := scanJSONValue(decoder); err != nil {
				return err
			}
		}
		closing, err := decoder.Token()
		if err != nil {
			return err
		}
		if closing != json.Delim(']') {
			return errors.New("JSON array is not closed")
		}
	default:
		return fmt.Errorf("unexpected JSON delimiter %q", delimiter)
	}
	return nil
}

func requireEOF(decoder *json.Decoder) error {
	var trailing any
	if err := decoder.Decode(&trailing); err == io.EOF {
		return nil
	} else if err != nil {
		return err
	}
	return errors.New("multiple JSON values")
}
