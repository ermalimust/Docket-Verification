package main

import (
	"flag"
	"fmt"
	"os"
	"os/signal"
	"syscall"

	abciserver "github.com/cometbft/cometbft/abci/server"
	"github.com/cometbft/cometbft/libs/log"

	"accuchain/tdsc/cometbft/app"
	"accuchain/tdsc/cometbft/workpolicy"
)

func main() {
	listen := flag.String("listen", "tcp://127.0.0.1:26658", "ABCI socket address")
	stateDirectory := flag.String("state-dir", "./data", "application state directory")
	policyConfigPath := flag.String("policy-config", "", "public artifact-verification policy configuration")
	cache := flag.Bool("signature-cache", false, "memoize valid issuer signatures for this process")
	metrics := flag.Bool("signature-profile", false, "print cumulative signature counters at each commit")
	flag.Parse()
	if *policyConfigPath == "" {
		fatal("--policy-config is required")
	}
	config, err := workpolicy.LoadConfig(*policyConfigPath)
	if err != nil {
		fatal("load policy config: %v", err)
	}
	application, err := app.NewApplication(*stateDirectory, config)
	if err != nil {
		fatal("create application: %v", err)
	}
	capacity := 0
	if *cache {
		capacity = workpolicy.MaxEntries
	}
	if *metrics || *cache {
		application.ConfigureSignatureCache(capacity, *metrics)
	}
	server, err := abciserver.NewServer(*listen, "socket", application)
	if err != nil {
		fatal("create ABCI server: %v", err)
	}
	server.SetLogger(log.NewTMLogger(log.NewSyncWriter(os.Stdout)))
	if err := server.Start(); err != nil {
		fatal("start ABCI server: %v", err)
	}
	fmt.Printf("ACCUCHAIN_ABCI_READY listen=%s state_dir=%s\n", *listen, *stateDirectory)

	interrupt := make(chan os.Signal, 1)
	signal.Notify(interrupt, os.Interrupt, syscall.SIGTERM)
	<-interrupt
	if err := server.Stop(); err != nil {
		fatal("stop ABCI server: %v", err)
	}
}

func fatal(format string, arguments ...any) {
	fmt.Fprintf(os.Stderr, format+"\n", arguments...)
	os.Exit(1)
}
