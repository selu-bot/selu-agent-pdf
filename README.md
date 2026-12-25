# selu-agent-pdf

Selu agent that creates PDF documents from structured content and optional
images. The PDF is handed to the conversation as a file: the person sees it
with the reply, and its `artifact_id` can be passed to another skill's tool
(mail, a messenger) under `attachments`. Pictures that are already files of
the conversation go into a document the same way, as `attachments`.

## Tests

```bash
scripts/test.sh
```

Builds the image and runs the tests inside it. Nothing talks to a real site:
pictures are handed over as files and addresses are stand-ins. A release
(a `v*` tag) runs them first.

## Local build

```bash
./build.sh
```

This will:

1. Build the capability image `selu-cap-pdf:latest`
2. Create `agent.tar.gz` for marketplace/manual installation
