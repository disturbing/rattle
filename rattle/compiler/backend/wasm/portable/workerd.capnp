using Workerd = import "/workerd/workerd.capnp";
const config :Workerd.Config = (
  services = [(name = "main", worker = (
    modules = [
      (name = "worker.mjs", esModule = embed "worker.mjs"),
      (name = "probe.mjs", esModule = embed "probe.mjs"),
      (name = "example.wasm", wasm = embed "example.wasm")],
    # Only the probe needs this binding; a real Worker gets its modules as files.
    bindings = [(name = "unsafe", unsafeEval = void)],
    compatibilityDate = "2025-06-01"))],
  sockets = [(name = "http", address = "127.0.0.1:18787", http = (), service = "main")]);
