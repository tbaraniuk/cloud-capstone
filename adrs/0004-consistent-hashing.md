# ADR-0004: Consistent hashing

- **Milestone:** M2 — Sharding the load

## Glossary

- **Hash function:** turns a key into a number. The same key always gives the
  same number.
- **Hash ring:** the range of hash numbers drawn as a circle. A key belongs to
  the first shard point clockwise from it.
- **Virtual node (vnode):** one of many points on the ring that belong to one
  shard.
- **Murmur3:** a fast, non-cryptographic hash function.
- **SHA-256, MD5:** cryptographic hash functions. They resist deliberate
  collisions (MD5 no longer does), and they are slower.
- **XOR:** a bit operation that gives 1 when two bits differ.

## Context

The coordinator hashes the key of a request and selects a shard. The
number of shards is not fixed: a shard can be created, removed, or fail
at any time.

With simple `hash(key) % N` (N is the number of shards), every change of
N moves most of the keys to other shards, so most of the data must be
moved. This is not acceptable, so we use consistent hashing. This ADR
lists the options of the algorithm.

## Decision

Hash ring with virtual nodes (option 3).

We expect few shards. With one point per shard the arcs are very uneven,
and virtual nodes fix this. Adding a shard moves only about 1/(N+1) of
keys.

Number of virtual nodes: `K = 100` per shard. More vnodes give a more even
split, but the gain gets smaller while the ring keeps growing.

Share of the largest of 2 shards (a fair share is 50%), average of a
simulation over 200 random sets of shard addresses, Murmur3-32:

| K   | Largest shard |
|-----|---------------|
| 1   | ~75%          |
| 10  | ~59%          |
| 100 | ~53%          |
| 500 | ~51.5%        |

## Hash function

MurmurHash3, 32-bit variant (`MurmurHash3_x86_32`). It is fast and spreads
keys evenly. Clients are trusted, so a cryptographic hash is not needed.

Murmur3 is fast because it does only a multiplication, a rotation, and
an XOR for every 4 bytes of the key (about 2 operations per byte). The
steps are easy to reverse, so someone can build colliding keys on
purpose. This is fine here because clients are trusted.

Other options:

- **SHA-256.** A cryptographic hash. It runs 64 rounds for every 64-byte
  block, so even a short key costs a full block (about 20–30 operations
  per byte). It is several times slower than Murmur3. Its resistance to
  deliberate collisions is not needed here.
- **MD5.** A cryptographic hash, now broken (collisions can be found), but
  for sharding the spread of keys is what matters, and MD5 spreads them
  well. Dynamo uses it. It is slower than Murmur3 and gives no benefit
  here.

The output is 32 bits, which matches the ring size `0`–`2^32-1`. We have
little data, so 32 bits are enough to start. If collisions become a
problem, we can move to 128 bits.

The seed is a fixed constant, the same in every coordinator, so the same
key always gives the same hash.

## Considered options

1. Standard hashing (modulo).
2. Hash ring.
3. Hash ring with virtual nodes.
4. Jump consistent hash.
5. Fixed partitions.

### Option 1: Standard hashing (modulo)

```
shard = hash(key) % N
```

Every key goes to the shard whose index is the remainder of the division.

When one shard is added, N/(N+1) of all keys move.

<img src="images/0004-fig8-static-hash-node-added.png" alt="Static hash partitioning, node added" width="400">

**Pros**
- One line, no state to store.
- Fast.

**Cons**
- Adding or removing one shard moves N/(N+1) of all keys.

### Option 2: Hash ring

The hash space (for example `0`–`2^32-1`) is bent into a circle. The hash
of each shard (for example of its address) is a point on the circle. A key
is hashed with the same function, and it belongs to the first shard point
found going clockwise from the key.

<img src="images/0004-fig12-hash-ring.png" alt="Consistent hash ring" width="400">

Adding a shard takes over only the arc between it and the previous point
(about 1/(N+1) of keys). Other keys keep their shard, and N is not in the
formula.

**Problem: the arcs are not equal.** The hash is random, so a few shard
points land on the circle at random places. Keys are spread evenly over
the circle, but the arcs owned by the shards are not. Two shards can get
an arc split like 98% / 2%, and one shard then holds almost all the data
and takes almost all the load.

<img src="images/0004-fig19-non-uniform-nodes.png" alt="Non-uniform positioning of nodes" width="400">

**Pros**
- Adding or removing a shard moves only about 1/(N+1) of keys.
- Any shard can join, leave, or fail. No numbering.

**Cons**
- Uneven load: one shard can get almost all the data.
- The sorted ring of points must be stored and searched.

### Option 3: Hash ring with virtual nodes

Each shard has many points on the circle instead of one, for example
`shard-1#0`, `shard-1#1`, … `shard-1#K`. Each point is a virtual node
(vnode) and is hashed like a shard. A key is found the same way as in
Option 2, and the owner of the vnode is the shard.

A shard owns many small arcs scattered around the circle. The more
vnodes, the closer the sum of a shard's arcs is to an equal share, so the
split gets closer to even. The cost is a bigger ring: `shards × K`
points to store and search.

**Pros**
- Same small key movement as Option 2.
- Load is close to even, better with a bigger `K`.
- Any shard can join, leave, or fail. No numbering.

**Cons**
- The ring is `shards × K` points: more memory, slower search.
- `K` must be chosen and tuned.

### Option 4: Jump consistent hash

Jump hash (Lamping and Veach, Google, 2014) takes a key and the number of
shards `N` and returns a number from `0` to `N-1`. It needs no ring and no
memory, and it moves only about 1/(N+1) of keys when `N` grows.

**Problem: shards are only numbers.** The algorithm knows shards only as
`0 … N-1`. When shards are added or removed, the numbers must stay a
continuous range starting from `0`, so we would have to keep our own list
that maps each number to a real shard. A shard can be removed only from
the end of the range. If a shard in the middle fails, its number must be
given to the last shard, or all shards after it must be renumbered, and
keys move. In our system shards are created, removed, and fail all the
time, so this list would have to be reordered and kept in sync on every
change.

**Pros**
- No ring and no memory. Very fast.
- Load is even by design.
- Moves only about 1/(N+1) of keys when `N` grows.

**Cons**
- We must store and keep in sync the number-to-shard list.
- A shard can be removed only from the end of the range.
- A failure in the middle means renumbering, and keys move.

### Option 5: Fixed partitions

The number of partitions is fixed at the start (for example 16384 in Redis
Cluster). A key goes to a partition by `hash(key) % partitions`, and the
partitions are divided between the shards. A shard change moves whole
partitions, not single keys. The partition count never changes.

**Pros**
- Simple: a key never changes its partition, only the partition-to-shard
  table changes.

**Cons**
- Hard to scale: the number of partitions cannot be changed later.
- The more shards we add, the fewer partitions each has, and the harder it
  is to split them equally. Many partitions must move on each change.

## Sources

<img src="images/0004-data-sharding-algorithms.png" alt="Top 4 data sharding algorithms" width="500">

- [Top 4 Data Sharding Algorithms Explained](https://bytebytego.com/guides/top-4-data-sharding-algorithms-explained/),
  ByteByteGo. Source of the figure above: hash-based (modulo) sharding and
  consistent hashing with vnodes.
- [Consistent hashing algorithm](https://highscalability.com/consistent-hashing-algorithm/),
  High Scalability, 2023. A repost of
  [Consistent hashing explained](https://systemdesign.one/consistent-hashing-explained/)
  from systemdesign.one. Its figures cover each option: static hash
  partitioning with a node added (Fig 8), the hash ring (Fig 12),
  non-uniform node positions (Fig 19), and virtual nodes (Fig 20).
- [A Fast, Minimal Memory, Consistent Hash Algorithm](https://arxiv.org/abs/1406.2294),
  J. Lamping and E. Veach, Google, 2014. The paper that introduces jump
  consistent hash (Option 4).
- [Dynamo: Amazon's Highly Available Key-value Store](https://www.allthingsdistributed.com/files/amazon-dynamo-sosp2007.pdf),
  DeCandia et al., 2007. Strategy 3: fixed equal-sized partitions (Option 5).
- [Redis Cluster specification](https://redis.io/docs/latest/operate/oss_and_stack/reference/cluster-spec/).
  16384 fixed hash slots divided between nodes (Option 5).
