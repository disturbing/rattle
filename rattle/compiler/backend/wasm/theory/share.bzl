# Copyright 2026 d-rattle contributors
# SPDX-License-Identifier: Apache-2.0

"""The AnTT backend's definitions as a crate's specs, so that git has them once. share.sh says what it writes."""

def _output(path):
    for folder, to in [("bootstrap/backend/src/", "Mini"), ("compiler/backend/wasm/backend/src/", "Backend")]:
        if folder in path:
            rest = path.split(folder)[1]
            return "specs/%s.antt" % to if rest == "Lib.antt" else "specs/%s/%s" % (to, rest)
    return "specs/Listing/" + path.split("/")[-1]

def _shared_specs_impl(ctx):
    lib = ctx.actions.declare_file("specs/Listing.antt")
    outputs = [ctx.actions.declare_file(_output(file.short_path)) for file in ctx.files.srcs] + [lib]
    ctx.actions.run(
        executable = ctx.executable._share,
        arguments = [lib.dirname] + [file.path for file in ctx.files.srcs],
        inputs = ctx.files.srcs,
        outputs = outputs,
        mnemonic = "ShareSpecs",
        use_default_shell_env = True,
    )
    return [DefaultInfo(files = depset(outputs))]

shared_specs = rule(
    implementation = _shared_specs_impl,
    attrs = {
        "srcs": attr.label_list(allow_files = [".antt"], mandatory = True),
        "_share": attr.label(default = "share.sh", allow_single_file = True, executable = True, cfg = "exec"),
    },
)
