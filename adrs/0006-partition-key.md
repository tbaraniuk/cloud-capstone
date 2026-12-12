# ADR-0006: Partition key

- **Milestone:** M2 — Sharding the load

## Glossary

- **Partition key:** the value that is hashed to choose the shard.
- **Sort key:** a second part of the key that orders the records inside one
  partition key.
- **Hot partition (hot shard):** a shard that gets far more data or traffic
  than the others.
- **Hash tag:** a part of the key, written in braces, that is hashed instead
  of the whole key, so keys with the same tag land on one shard.
- **CRC16:** a 16-bit checksum that Redis Cluster uses as its hash function.

## Context

The coordinator hashes a value to choose a shard (ADR-0004). This value
is the partition key, and we must decide what it is. The choice decides
which records are stored together and how evenly the load is spread (hot
partitions).

## Decision

Option 2 (partition key and sort key).

- The sort key lets us read related records from one shard, in order.
- Option 6 (key with a suffix) is not adopted now. We have little data, so
  hot partitions are not a problem yet.

## Consequences

- All records with the same partition key are on one shard. A key with too
  much data or traffic overloads that shard.
- If hot keys become a problem, the suffix can be added later (Option 6).

## Considered options

1. Single attribute.
2. Partition key and sort key.
3. Composite partition key.
4. Range partitioning.
5. Hash tag.
6. Key with a suffix.
7. System-generated key.

### Option 1: Single attribute

The table names one attribute (for example `user_id`) as its key. Its
value is hashed, and the record goes to the shard that owns the hash.

Used by: DynamoDB (table with only a partition key), Cassandra (simple
primary key), Cosmos DB (one property as the partition key path).

**Pros**
- Simplest model, one lookup by key.
- Even spread if the attribute has many different values.

**Cons**
- No range queries inside a group of related records.
- A skewed attribute makes a hot shard.

### Option 2: Partition key and sort key

The primary key has two parts. The partition key is hashed to choose the
shard, and the sort key orders the records inside it (see Appendix).

Used by: DynamoDB (partition key and sort key), Cassandra and ScyllaDB
(partition key and clustering columns).

**Pros**
- Range queries and ordering inside one partition key.
- Related records are stored together.

**Cons**
- A partition key with many records makes one big, hot shard.
- A range query works only inside one partition key, not across them.
- The table definition and the API need two key fields, and the sort key
  needs ordered storage on the shard.

### Option 3: Composite partition key

Several attributes together form the partition key. They are joined and
hashed as one value, for example `(tenant_id, user_id)`.

Used by: Cassandra (`PRIMARY KEY ((a, b), c)`). In DynamoDB the usual way is
to join the attributes into one string by hand, for example
`tenant#user`.

**Pros**
- More different values than one attribute, so better spread.
- Records of one `(tenant, user)` are still together.

**Cons**
- A query must give all attributes of the key. A query by `tenant_id`
  alone goes to every shard.

### Option 4: Range partitioning

The key is not hashed. The key space is cut into ordered ranges (`A–F`,
`G–M`, …), and each range belongs to a shard. Neighbouring keys are on the
same shard.

Used by: Bigtable and HBase (row key), Spanner and CockroachDB (primary
key), MongoDB (ranged shard key, the other mode is hashed).

**Pros**
- Range queries and ordered scans over the whole table, with no sort key.
- A split or a merge of a range moves only neighbouring keys.

**Cons**
- Increasing keys (time, counter) send all new writes to the last range:
  one hot shard.
- The coordinator must keep and update a table of ranges and split ranges
  that grow too big.

### Option 5: Hash tag

The key is one string, and only the part in braces is hashed. Keys
`{user:42}:cart` and `{user:42}:orders` have the same hash, so they are on
the same shard. There is no table schema.

Used by: Redis Cluster (hash tags, `CRC16` of the tag).

Example: the hash covers only the text inside the braces.

- `{user:42}:cart` hashes `user:42`, shard 3
- `{user:42}:orders` hashes `user:42`, shard 3
- `user:42:orders` has no braces, so the whole string is hashed, and it may
  land on another shard

The last key is a client mistake. No error is raised, and the related keys
are split.

**Pros**
- Grouping with no schema and no sort key.
- Multi-key operations on one group stay on one shard.

**Cons**
- The client must write the braces correctly. A mistake silently puts
  related keys on different shards.
- No order and no range queries.
- Too many keys with one tag make a hot shard.

### Option 6: Key with a suffix

A hot key gets a number added, for example `hot_key#0` … `hot_key#9`. The
writes are spread over ten values of the key, so over several shards.

Used by: DynamoDB (documented as write sharding).

**Pros**
- Fixes a hot key without changing the hash or the algorithm.
- Can be done by the client, no support from the coordinator.

**Cons**
- A read must ask all suffixes and merge the results.
- The number of suffixes must be chosen in advance and is hard to change.

### Option 7: System-generated key

The system makes the key, for example a random UUID (Universally Unique
Identifier), and the user does not choose it.

Used by: MongoDB (`_id` is generated if the client does not give one;
commonly used with a hashed shard key).

Example: user 42 has three orders. The system gives each order a random
UUID, and the hash puts them on different shards:

- order 1, `a3f9…`, shard 2
- order 2, `7b01…`, shard 5
- order 3, `e44c…`, shard 1

A read by UUID goes to one shard. A query "all orders of user 42" cannot
use the key, so the coordinator asks every shard. With `user_id` as the
key (Option 1), the three orders would be on one shard.

**Pros**
- Even spread by design.
- Works when the data has no natural key.

**Cons**
- Records of one user are not together, so a query "all records of user X"
  goes to every shard.
- The client must store the generated key to read the record later.

## Sources

- [DynamoDB core components](https://docs.aws.amazon.com/amazondynamodb/latest/developerguide/HowItWorks.CoreComponents.html),
  AWS. Partition key and sort key (Options 1, 2).
- [Designing partition keys in DynamoDB](https://docs.aws.amazon.com/amazondynamodb/latest/developerguide/bp-partition-key-design.html),
  AWS. Composite keys and write sharding (Options 3, 6).
- [Cassandra: data definition, primary key](https://cassandra.apache.org/doc/latest/cassandra/developing/cql/ddl.html),
  Apache Cassandra. Partition key, composite partition key, clustering
  columns (Options 1, 2, 3).
- [MongoDB shard keys](https://www.mongodb.com/docs/manual/core/sharding-shard-key/).
  Hashed and ranged shard keys (Options 4, 7).
- [Bigtable schema design](https://cloud.google.com/bigtable/docs/schema-design),
  Google Cloud. Row key and range partitioning (Option 4).
- [CockroachDB distribution layer](https://www.cockroachlabs.com/docs/stable/architecture/distribution-layer).
  Range partitioning (Option 4).
- [Partitioning in Azure Cosmos DB](https://learn.microsoft.com/en-us/azure/cosmos-db/partitioning-overview),
  Microsoft. Partition key path (Option 1).
- [Redis Cluster specification](https://redis.io/docs/latest/operate/oss_and_stack/reference/cluster-spec/).
  Hash tags (Option 5).

## Appendix: Sort key

A sort key is a second part of the primary key. The partition key chooses
the shard. Inside the shard, records with the same partition key are kept
in order of the sort key. The pair (partition key, sort key) identifies one
record. In Cassandra the sort key is called a clustering column.

Example: partition key `user_id`, sort key `created_at`. All orders of one
user are on one shard, ordered by time.

Why it helps:

- A hash destroys order, so without a sort key there is no range query.
  With it, "orders of user 42 between two dates" is one read of a sorted
  run on one shard, not a request to every shard.
- Records that belong together (one user's orders) are stored together and
  are read in one request.
- "Latest N records" and "first record" need no sorting at read time.

Cost: all records with the same partition key live on one shard. A key
with too many records or too much traffic overloads that shard.
