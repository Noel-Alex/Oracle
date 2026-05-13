"""Quick NATS JetStream test - publish and verify vectors."""
import sys, os, time, math, random, uuid, json
sys.path.insert(0, '/home/nol/Documents/hermes-projects/oracle')

import asyncio
import nats

async def test_nats():
    nc = await nats.connect("nats://localhost:4222")
    js = nc.jetstream()
    
    # Create stream
    try:
        await js.stream_info("test_embeddings")
    except:
        from nats.js.api import StreamConfig, RetentionPolicy, StorageType
        await js.add_stream(
            config=StreamConfig(
                name="test_embeddings",
                subjects=["test.embedding.*"],
                retention=RetentionPolicy.WORK_QUEUE,
                storage=StorageType.FILE,
            )
        )
    
    N = 2948
    start = time.time()
    acked = 0
    failed = 0
    
    for i in range(N):
        v = [random.gauss(0, 1) for _ in range(256)]
        norm = math.sqrt(sum(x*x for x in v))
        data = {
            "id": str(uuid.uuid5(uuid.NAMESPACE_DNS, f"doc_{i}")),
            "vector": [round(x, 6) for x in v],
            "metadata": {"doc": f"doc_{i}", "index": i},
        }
        
        try:
            ack = await js.publish(
                subject=f"test.embedding.{i}",
                payload=json.dumps(data).encode(),
                timeout=10,
            )
            acked += 1
        except Exception as e:
            failed += 1
    
    elapsed = time.time() - start
    
    info = await js.stream_info("test_embeddings")
    
    print(f"Published: {acked}")
    print(f"Failed:    {failed}")
    print(f"Stream msgs: {info.state.messages}")
    print(f"Time:      {elapsed:.2f}s")
    print(f"Throughput: {N/elapsed:.0f} msgs/sec")
    print(f"{'PASS' if acked == N else 'FAIL'}: {acked}/{N} in JetStream")
    
    await nc.close()
    return acked == N

if __name__ == "__main__":
    result = asyncio.run(test_nats())
    sys.exit(0 if result else 1)
