import abc
import asyncio
import logging
from typing import List, Dict, Any, Optional
from falkordb.asyncio import FalkorDB
from falkordb.node import Node
from falkordb.edge import Edge

logger = logging.getLogger(__name__)

class GraphDatabaseAdapter(abc.ABC):
    @abc.abstractmethod
    async def connect(self) -> None:
        """Establish connection to the database."""
        pass

    @abc.abstractmethod
    async def close(self) -> None:
        """Close connection to the database."""
        pass

    @abc.abstractmethod
    async def run_query(
        self,
        query: str,
        parameters: Optional[Dict[str, Any]] = None,
        timeout: float = 30.0,
        max_retries: int = 3,
    ) -> List[Dict[str, Any]]:
        """Run a cypher query and return result records as dicts."""
        pass

    @abc.abstractmethod
    async def run_batch(
        self,
        query: str,
        batch_params: List[Dict[str, Any]],
        timeout: float = 30.0,
    ) -> List[Dict[str, Any]]:
        """Run a query using batch parameters."""
        pass


class FalkorDBAdapter(GraphDatabaseAdapter):
    def __init__(
        self,
        host: str = "localhost",
        port: int = 6379,
        password: str = "",
        graph_name: str = "oracle",
    ):
        self.host = host
        self.port = port
        self.password = password
        self.graph_name = graph_name
        self._db = None
        self._graph = None

    async def connect(self) -> None:
        self._db = FalkorDB(
            host=self.host,
            port=self.port,
            password=self.password if self.password else None,
        )
        self._graph = self._db.select_graph(self.graph_name)
        # Verify connectivity by running a simple query
        await self._graph.query("RETURN 1")
        logger.info("falkordb_adapter_connected host=%s port=%s graph=%s", self.host, self.port, self.graph_name)

    async def close(self) -> None:
        if self._db and hasattr(self._db, "aclose"):
            await self._db.aclose()
            logger.info("falkordb_adapter_closed")

    def _serialize_value(self, val: Any) -> Any:
        if isinstance(val, Node):
            # FalkorDB node - return properties dict
            return dict(val.properties)
        elif isinstance(val, Edge):
            # FalkorDB edge - return properties dict
            return dict(val.properties)
        elif isinstance(val, list):
            return [self._serialize_value(v) for v in val]
        elif isinstance(val, tuple):
            return tuple(self._serialize_value(v) for v in val)
        elif isinstance(val, dict):
            return {k: self._serialize_value(v) for k, v in val.items()}
        else:
            return val

    async def run_query(
        self,
        query: str,
        parameters: Optional[Dict[str, Any]] = None,
        timeout: float = 30.0,
        max_retries: int = 3,
    ) -> List[Dict[str, Any]]:
        last_exception = None
        for attempt in range(max_retries + 1):
            try:
                res = await self._graph.query(query, parameters)

                # Convert results to List[Dict]
                # res.header is [[type, name], ...]
                keys = [col[1] for col in res.header] if res.header else []
                records = []
                if res.result_set:
                    for row in res.result_set:
                        rec = {}
                        for k, val in zip(keys, row):
                            rec[k] = self._serialize_value(val)
                        records.append(rec)
                return records

            except Exception as exc:
                last_exception = exc
                exc_name = type(exc).__name__
                is_transient = "Connection" in exc_name or "Timeout" in exc_name or "BusyLoading" in exc_name

                if is_transient and attempt < max_retries:
                    backoff = min(0.5 * (2 ** attempt), 10)
                    logger.warning(
                        "falkordb_transient_error attempt=%d/%d backoff=%.1fs error=%s",
                        attempt + 1, max_retries, backoff, exc_name,
                    )
                    await asyncio.sleep(backoff)
                    continue
                raise last_exception
        raise last_exception

    async def run_batch(
        self,
        query: str,
        batch_params: List[Dict[str, Any]],
        timeout: float = 30.0,
    ) -> List[Dict[str, Any]]:
        return await self.run_query(
            query,
            {"batch": batch_params},
            timeout=timeout,
        )

    async def write_entities_batch(
        self,
        entities: List[Dict[str, str]],
        timeout: float = 60.0,
    ) -> int:
        """Batch-write entity nodes using UNWIND for high throughput.

        Args:
            entities: List of {name, label} dicts
            timeout: Query timeout

        Returns:
            Number of entities written
        """
        if not entities:
            return 0

        # Deduplicate
        seen = set()
        unique = []
        for e in entities:
            key = (e["name"], e.get("label", "Entity"))
            if key not in seen:
                seen.add(key)
                unique.append(e)

        # UNWIND batch in chunks of 500 to avoid query timeout
        total_written = 0
        chunk_size = 500

        for i in range(0, len(unique), chunk_size):
            chunk = unique[i:i + chunk_size]
            query = """
                UNWIND $entities AS ent
                MERGE (e:Entity:%(label)s {name: ent.name})
                ON CREATE SET e.created_at = timestamp()
            """ % {"label": chunk[0].get("label", "Entity")} if len(set(e.get("label", "Entity") for e in chunk)) == 1 else """
                UNWIND $entities AS ent
                MERGE (e:Entity {name: ent.name})
                ON CREATE SET e.label = ent.label, e.created_at = timestamp()
            """

            params = {"entities": chunk}
            await self.run_query(query, params, timeout=timeout)
            total_written += len(chunk)

        return total_written

    async def write_edges_batch(
        self,
        edges: List[Dict[str, str]],
        timeout: float = 60.0,
    ) -> int:
        """Batch-write edges using UNWIND for high throughput.

        Args:
            edges: List of {source, target, relation} dicts
            timeout: Query timeout

        Returns:
            Number of edges written
        """
        if not edges:
            return 0

        total_written = 0
        chunk_size = 500

        for i in range(0, len(edges), chunk_size):
            chunk = edges[i:i + chunk_size]
            query = """
                UNWIND $edges AS edge
                MATCH (a:Entity {name: edge.source})
                MATCH (b:Entity {name: edge.target})
                CREATE (a)-[:%(relation)s]->(b)
            """ % {"relation": chunk[0].get("relation", "COOCCURS_WITH")} if len(set(e.get("relation", "COOCCURS_WITH") for e in chunk)) == 1 else """
                UNWIND $edges AS edge
                MATCH (a:Entity {name: edge.source})
                MATCH (b:Entity {name: edge.target})
                CREATE (a)-[r:COOCCURS_WITH {type: edge.relation}]->(b)
            """

            params = {"edges": chunk}
            await self.run_query(query, params, timeout=timeout)
            total_written += len(chunk)

        return total_written


class Neo4jAdapter(GraphDatabaseAdapter):
    def __init__(self, driver):
        self.driver = driver

    async def connect(self) -> None:
        await self.driver.connect()

    async def close(self) -> None:
        await self.driver.close()

    async def run_query(
        self,
        query: str,
        parameters: Optional[Dict[str, Any]] = None,
        timeout: float = 30.0,
        max_retries: int = 3,
    ) -> List[Dict[str, Any]]:
        return await self.driver.run_query(query, parameters, timeout, max_retries)

    async def run_batch(
        self,
        query: str,
        batch_params: List[Dict[str, Any]],
        timeout: float = 30.0,
    ) -> List[Dict[str, Any]]:
        return await self.driver.run_batch(query, batch_params, timeout)
