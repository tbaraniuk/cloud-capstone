# ADR-0005: API protocol and format

- **Milestone:** M2 — Sharding the load

## Glossary

- **CRUD:** create, read, update, delete: the four basic operations on
  records.
- **OpenAPI:** a file format that describes an HTTP API. Tools make
  documentation and client code from it.
- **protobuf (Protocol Buffers):** a binary message format. Messages and
  services are defined in a `.proto` file, and code is generated from it.
- **gRPC:** a framework that calls a remote function with protobuf messages
  over HTTP/2.
- **GraphQL:** an API with one endpoint where the client writes a query that
  names the exact fields it wants.
- **JSON-RPC:** a protocol that sends a function name and parameters as JSON.
- **FastAPI:** the Python web framework that serves our HTTP API.

## Context

The coordinator needs an API for registering a table definition, for CRUD
over table records, and for registering shards. This ADR lists the options.

## Decision

HTTP API with JSON, one POST per operation (option 7), served by FastAPI.

We have little data, so a simple setup and debugging with curl matter more
than serialization speed.

## Considered options

1. REST (Representational State Transfer) with OpenAPI.
2. gRPC.
3. Connect RPC (Remote Procedure Call).
4. GraphQL.
5. JSON-RPC.
6. DynamoDB-style API.
7. HTTP API with JSON, one POST per operation.

### Option 1: REST with OpenAPI

Resources are addressed by URL, and HTTP methods are the operations, for
example `PUT /tables/users/items/42`. The body is usually JSON. The API is
described by an OpenAPI spec.

Docs: [REST (Fielding's dissertation)](https://www.ics.uci.edu/~fielding/pubs/dissertation/rest_arch_style.htm),
[OpenAPI specification](https://spec.openapis.org/oas/latest.html)

Example from the Swagger Petstore, the public demo API of the OpenAPI
tooling. The resource is addressed by URL and the HTTP method is the
operation (`GET` reads pet number 4):

```bash
curl -X GET \
  --header 'accept: application/json' \
  https://petstore3.swagger.io/api/v3/pet/4
```

```json
{"id":4,"category":{"id":1,"name":"Dogs"},"name":"Dog 1","photoUrls":["url1","url2"],"tags":[{"id":1,"name":"tag1"},{"id":2,"name":"tag2"}],"status":"available"}
```

**Pros**
- Easy to test and debug: curl or a browser is enough.
- Works with every HTTP tool, proxy, and load balancer.
- The OpenAPI spec gives documentation and generated clients.
- Familiar to every reader of the repo.

**Cons**
- JSON is text, so messages are larger and slower to parse than binary.
- No strict schema at runtime unless the server validates it.
- Operations that are not about a resource (for example "register shard")
  fit the URL model less naturally.

### Option 2: gRPC

Services and messages are defined in a protobuf (Protocol Buffers) file.
Client and server code is generated from it. Messages are binary and are
sent over HTTP/2.

Docs: [grpc.io](https://grpc.io/)

Example: the Hello World service from the gRPC repository. The contract:

```proto
service Greeter {
  rpc SayHello (HelloRequest) returns (HelloReply) {}
}

message HelloRequest {
  string name = 1;
}

message HelloReply {
  string message = 1;
}
```

A call with `grpcurl`:

```bash
grpcurl -plaintext \
  -d '{"name": "world"}' \
  localhost:50051 \
  helloworld.Greeter/SayHello
```

```json
{"message": "Hello world"}
```

**Pros**
- Strict, typed contract; the generated code catches mismatches at build
  time.
- Compact binary messages, fast to encode and decode.
- Supports streaming, which can be useful later for replication.

**Cons**
- Cannot be called with plain curl; needs a tool such as `grpcurl`.
- Needs a protobuf toolchain and code generation step.
- Browsers cannot call it directly without a proxy (gRPC-Web).
- Binary messages are harder to read when debugging.

### Option 3: Connect RPC

A protobuf-based framework from Buf. The same handler serves three
protocols: gRPC, gRPC-Web, and the Connect protocol (plain HTTP POST with
JSON or protobuf body).

Docs: [connectrpc.com](https://connectrpc.com/)

Example from the Connect demo service. The same server can be called with
plain curl (Connect protocol):

```bash
curl \
  --header 'Content-Type: application/json' \
  --data '{"sentence": "I feel happy."}' \
  https://demo.connectrpc.com/connectrpc.eliza.v1.ElizaService/Say
```

```json
{"sentence": "Feeling happy? Tell me more."}
```

and with a gRPC client (gRPC protocol):

```bash
grpcurl \
  -d '{"sentence": "I feel happy."}' \
  demo.connectrpc.com:443 \
  connectrpc.eliza.v1.ElizaService/Say
```

```json
{"sentence": "Feeling happy? Tell me more."}
```

So the service can be used from any HTTP client and from any gRPC client.

**Pros**
- Same typed contract and code generation as gRPC.
- Can be called with curl using JSON.
- Compatible with gRPC clients.
- Works over HTTP/1.1 and HTTP/2.

**Cons**
- Same protobuf toolchain as gRPC.
- Smaller community and less known than REST and gRPC.
- Library support depends on the language; some languages have no
  official implementation.

### Option 4: GraphQL

One endpoint. The client sends a query that states exactly which fields it
wants. The server has a typed schema.

Docs: [graphql.org](https://graphql.org/)

Example from a public GraphQL API. The client asks for exactly three
fields:

```bash
curl -X POST https://countries.trevorblades.com/graphql \
  --header 'Content-Type: application/json' \
  --data '{"query": "{ country(code: \"UA\") { name capital currency } }"}'
```

```json
{"data":{"country":{"capital":"Kyiv","currency":"UAH","name":"Ukraine"}}}
```

**Pros**
- The client chooses the shape of the response, so no over-fetching.
- Typed schema with introspection.
- One request can read several related resources.

**Cons**
- Built for flexible queries over related data. A key-value store has
  simple get/put by key, so the main advantage is not used.
- Needs a schema, resolvers, and a server library; more code than the
  other options for the same four operations.
- Caching by URL does not work, since all requests go to one endpoint.

### Option 5: JSON-RPC

A small spec for calling methods by name. The client sends one HTTP POST
with a JSON body like `{"jsonrpc": "2.0", "method": "put", "params":
{...}, "id": 1}` to a single endpoint. The server answers with a result or
an error object.

Docs: [JSON-RPC 2.0 specification](https://www.jsonrpc.org/specification)

Example from the specification (call the method `subtract`):

```
--> {"jsonrpc": "2.0", "method": "subtract", "params": [42, 23], "id": 1}
<-- {"jsonrpc": "2.0", "result": 19, "id": 1}
```

**Pros**
- Very simple: one endpoint, no URL design, no code generation needed.
- Methods map directly to the coordinator operations (`exists`, `create`,
  `delete`, `read`, `register_shard`).
- Can be called with curl.
- Supports batch requests (several calls in one message).

**Cons**
- No standard schema or documentation format like OpenAPI; the contract
  must be described by hand.
- No typed generated clients by default.
- All requests go to one URL, so HTTP caching, per-route metrics, and
  per-route rules in proxies do not work out of the box.
- JSON is text, so messages are larger than binary.

### Option 6: DynamoDB-style API

The API copies the DynamoDB wire format. Every call is an HTTP POST to one
endpoint, the operation is named in the `X-Amz-Target` header (for example
`DynamoDB_20120810.PutItem`), and the body is JSON in which values are
wrapped with a type tag (`{"id": {"S": "42"}}`). It is JSON-RPC in
practice, with DynamoDB's operation names (`PutItem`, `GetItem`,
`DeleteItem`, `CreateTable`).

Docs: [DynamoDB API reference](https://docs.aws.amazon.com/amazondynamodb/latest/APIReference/Welcome.html)

Example: the `GetItem` sample request from the
[API reference](https://docs.aws.amazon.com/amazondynamodb/latest/APIReference/API_GetItem.html)
(shortened, the signing headers are left out):

```
POST / HTTP/1.1
Content-Type: application/x-amz-json-1.0
X-Amz-Target: DynamoDB_20120810.GetItem

{
    "TableName": "Thread",
    "Key": {
        "ForumName": {"S": "Amazon DynamoDB"},
        "Subject": {"S": "How do I update multiple items?"}
    }
}
```

**Pros**
- Matches the goal of the project, a light version of DynamoDB.
- Operation and table-definition model (partition key plus sort key, key
  schema) is already defined, so less API design is needed.
- Existing DynamoDB SDKs and tools could be pointed at the coordinator
  by changing the endpoint URL.
- The same YCSB DynamoDB binding could be reused for benchmarking.

**Cons**
- All requests go to one URL, so HTTP caching and per-route rules in
  proxies do not work.
- The typed-value format (`{"S": "42"}`) makes messages larger and harder
  to read.
- To be compatible with the SDKs, request signing (AWS Signature V4) and
  the exact error format must be handled or bypassed.
- There is no official spec file like OpenAPI; behavior is taken from the
  AWS documentation, and the full API is large.
- Shard registration is not part of DynamoDB, so a separate internal API
  is still needed.

### Option 7: HTTP API with JSON, one POST per operation

Each operation has its own URL, for example `POST /read`. All parameters
are in a JSON body.

```bash
curl -X POST localhost:8000/read \
  --header 'Content-Type: application/json' \
  --data '{"table": "users", "key": {"user_id": "42"}}'
```

**Pros**
- No protobuf toolchain and no code generation.
- Can be called with curl.
- Keys are in the body, so they need no URL encoding.

**Cons**
- Not REST: reads are POST, so HTTP proxies do not cache them.
- JSON messages are larger than binary and slower to parse.
- Error codes and streaming must be defined by us.

## Consequences

- Pydantic models in FastAPI check requests and give an OpenAPI description.
- For YCSB (Yahoo! Cloud Serving Benchmark) we need an adapter: write our
  own or find a ready one.
