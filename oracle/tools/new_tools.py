"""Domain-specific investigation tools for Epstein-document analysis.

This module adds four specialised graph-query tools for the Epstein corpus:

  temporal_query       — Build a timeline of Events, Flights, and FinancialRecords
                          within a date range, optionally filtered by entity.
  relationship_path    — Discover relationship paths between two entities (or
                          from one entity to all reachable others).
  passenger_list       — Retrieve flight manifests: passengers for a flight or
                          flights for a person, annotated with co-passengers.
  financial_flow       — Trace money movement to/from an entity across
                          FinancialRecord nodes, with transaction volume totals.

Each tool follows the established Pydantic schema + async executor pattern.
Call ``wire_domain_executors(registry, driver)`` to register all four tools
against a live GraphDatabaseAdapter-backed driver.

Usage
-----

    from oracle.tools.new_tools import wire_domain_executors
    from oracle.tools.registry import ToolRegistry

    registry = ToolRegistry()
    wire_domain_executors(registry, neo4j_driver)

    result = await registry.run_tool("temporal_query", {
        "entity_name": "Jeffrey Epstein",
        "start_date": "2000-01-01",
        "end_date": "2010-12-31",
    })
"""

from __future__ import annotations

import logging
import time
import uuid
from datetime import date as DateType
from typing import Any, Dict, List, Optional, Union

from pydantic import BaseModel, Field

from oracle.tools.schemas import ErrorCode, ToolError, ToolResult

logger = logging.getLogger("oracle.tools.new_tools")


# ============================================================================
# 1. Temporal Query schemas
# ============================================================================


class TimelineEntry(BaseModel):
    """A single chronological event on an entity's timeline."""

    entry_id: str = Field(description="Unique identifier for this timeline entry")
    date: str = Field(description="ISO-8601 date string (YYYY-MM-DD)")
    description: str = Field(description="Human-readable description of the event")
    entity_name: str = Field(description="Primary entity associated with this event")
    entity_type: str = Field(
        description="Node label: Event | Flight | FinancialRecord"
    )
    event_type: str = Field(description="Sub-type: meeting | deposition | flight | transfer | …")
    source_chunk_ids: List[str] = Field(
        default_factory=list,
        description="Chunk graph IDs that source this entry",
    )
    graph_node_id: str = Field(description="Neo4j / graph node ID for traceability")


class TemporalQueryInput(BaseModel):
    """Parameters for building a chronological timeline."""

    entity_name: Optional[str] = Field(
        default=None,
        description="Filter timeline to events involving this entity name",
    )
    entity_type: Optional[str] = Field(
        default=None,
        description="Constrain to a specific entity sub-type (Person, Flight, Event, …)",
    )
    start_date: Optional[str] = Field(
        default=None,
        description="ISO-8601 start date for the query window (inclusive)",
    )
    end_date: Optional[str] = Field(
        default=None,
        description="ISO-8601 end date for the query window (inclusive)",
    )
    event_types: Optional[List[str]] = Field(
        default=None,
        description="Filter by event sub-types (e.g. ['departure', 'arrival', 'transfer'])",
    )
    max_results: int = Field(
        default=50, ge=1, le=500,
        description="Maximum number of timeline entries to return",
    )


class TemporalQueryOutput(BaseModel):
    """Structured timeline result."""

    timeline: List[TimelineEntry] = Field(
        default_factory=list,
        description="Chronologically ordered timeline entries",
    )
    total_events: int = Field(description="Total events matching the query (before limit)")
    date_range_start: Optional[str] = Field(
        default=None,
        description="Earliest date found across all matching events",
    )
    date_range_end: Optional[str] = Field(
        default=None,
        description="Latest date found across all matching events",
    )
    query_exec_time_ms: float = Field(description="Query execution time in milliseconds")


# ============================================================================
# 2. Relationship Path schemas
# ============================================================================


class PathNode(BaseModel):
    """A single node along a relationship path."""

    node_id: str = Field(description="Graph node identifier")
    name: str = Field(description="Node display name (properties.name or node_id fallback)")
    labels: List[str] = Field(description="Node labels (Person, Organization, Event, …)")


class PathEdge(BaseModel):
    """A single edge along a relationship path."""

    edge_type: str = Field(description="Relationship type: KNOWS, FLEW_WITH, PAID, …")
    from_node: str = Field(description="Source node ID for this edge")
    to_node: str = Field(description="Target node ID for this edge")


class RelationshipPath(BaseModel):
    """A path between two (or from one to many) entities."""

    nodes: List[PathNode] = Field(description="Ordered list of nodes in the path")
    edges: List[PathEdge] = Field(description="Ordered list of edges connecting the nodes")
    path_length: int = Field(ge=0, description="Number of hops (edges) in the path")


class RelationshipPathInput(BaseModel):
    """Parameters for discovering relationship paths between entities."""

    source_entity: str = Field(
        min_length=1,
        description="Name or entity_id of the source/start entity",
    )
    target_entity: Optional[str] = Field(
        default=None,
        description="Name or entity_id of the target entity. If None, find all reachable entities.",
    )
    max_depth: int = Field(
        default=4, ge=1, le=10,
        description="Maximum relationship hop depth to explore",
    )
    relationship_types: Optional[List[str]] = Field(
        default=None,
        description="Filter by relationship types (e.g. ['FLEW_WITH', 'PAID', 'KNOWS'])",
    )
    max_paths: int = Field(
        default=25, ge=1, le=200,
        description="Maximum number of distinct paths to return",
    )


class RelationshipPathOutput(BaseModel):
    """Structured relationship path result."""

    paths: List[RelationshipPath] = Field(
        default_factory=list,
        description="Discovered relationship paths",
    )
    total_paths_found: int = Field(description="Total paths matched (before limit)")
    query_exec_time_ms: float = Field(description="Query execution time in milliseconds")


# ============================================================================
# 3. Passenger List schemas
# ============================================================================


class PassengerInfo(BaseModel):
    """A passenger record with flight and co-passenger context."""

    person_name: str = Field(description="Full name of the passenger")
    person_id: str = Field(description="Graph node ID of the Person entity")
    flight_id: Optional[str] = Field(
        default=None,
        description="Flight identifier (tail number / flight code)",
    )
    flight_date: Optional[str] = Field(
        default=None,
        description="Date of the flight (ISO-8601)",
    )
    departure: Optional[str] = Field(
        default=None,
        description="Departure location or airport code",
    )
    arrival: Optional[str] = Field(
        default=None,
        description="Arrival location or airport code",
    )
    aircraft: Optional[str] = Field(
        default=None,
        description="Aircraft tail number or model",
    )
    co_passengers: List[str] = Field(
        default_factory=list,
        description="Names of other passengers on the same flight",
    )


class PassengerListInput(BaseModel):
    """Parameters for retrieving flight manifests."""

    entity_name: Optional[str] = Field(
        default=None,
        description="Person name — find all flights for this person",
    )
    flight_id: Optional[str] = Field(
        default=None,
        description="Flight identifier — find all passengers on this flight",
    )
    date_range: Optional[List[str]] = Field(
        default=None,
        min_length=2, max_length=2,
        description="[start_date, end_date] ISO-8601 range to filter flights",
    )
    max_results: int = Field(
        default=100, ge=1, le=1000,
        description="Maximum number of passenger/flight records to return",
    )


class PassengerListOutput(BaseModel):
    """Structured passenger list result."""

    passengers: List[PassengerInfo] = Field(
        default_factory=list,
        description="Passenger records matching the query",
    )
    total_records: int = Field(description="Total records matched (before limit)")
    query_exec_time_ms: float = Field(description="Query execution time in milliseconds")


# ============================================================================
# 4. Financial Flow schemas
# ============================================================================


class FinancialTransaction(BaseModel):
    """A single financial transaction involving an entity of interest."""

    transaction_id: str = Field(description="Unique identifier for this transaction")
    from_entity: str = Field(description="Sender / source entity name")
    to_entity: str = Field(description="Recipient / target entity name")
    amount: float = Field(ge=0.0, description="Transaction amount in the stated currency")
    currency: str = Field(default="USD", description="ISO 4217 currency code")
    date: Optional[str] = Field(default=None, description="Transaction date (ISO-8601)")
    record_type: str = Field(
        description="Type of financial record: payment | wire_transfer | donation | settlement | …",
    )
    source_chunk_ids: List[str] = Field(
        default_factory=list,
        description="Chunk graph IDs that document this transaction",
    )
    notes: Optional[str] = Field(
        default=None,
        description="Additional context or memo field",
    )


class FinancialFlowInput(BaseModel):
    """Parameters for tracing money movement to/from an entity."""

    entity_name: str = Field(
        min_length=1,
        description="Entity name to trace financial flows for",
    )
    direction: str = Field(
        default="both",
        description="Flow direction: 'incoming' | 'outgoing' | 'both'",
    )
    min_amount: float = Field(
        default=0.0, ge=0.0,
        description="Minimum transaction amount to include (filter out noise)",
    )
    max_results: int = Field(
        default=100, ge=1, le=1000,
        description="Maximum number of transactions to return",
    )


class FinancialFlowOutput(BaseModel):
    """Structured financial flow result."""

    transactions: List[FinancialTransaction] = Field(
        default_factory=list,
        description="Financial transactions matching the query",
    )
    total_volume: float = Field(
        default=0.0,
        description="Sum of all matching transaction amounts",
    )
    total_transactions: int = Field(description="Total transactions matched (before limit)")
    query_exec_time_ms: float = Field(description="Query execution time in milliseconds")


# ============================================================================
# Registry metadata table
# ============================================================================

DOMAIN_TOOL_INPUT_SCHEMAS: Dict[str, type[BaseModel]] = {
    "temporal_query": TemporalQueryInput,
    "relationship_path": RelationshipPathInput,
    "passenger_list": PassengerListInput,
    "financial_flow": FinancialFlowInput,
}


# ============================================================================
# Async Executors
# ============================================================================


def _generate_entry_id(prefix: str) -> str:
    """Generate a short unique ID for a timeline entry or transaction."""
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


def _resolve_entity_ref(entity_ref: str) -> tuple[Optional[str], Optional[str]]:
    """Split an entity reference into (entity_id, name).

    If the ref starts with 'ent_' it is treated as an entity_id; otherwise
    it is treated as a name (which may be an exact match or fuzzy).
    """
    if entity_ref.startswith("ent_"):
        return (entity_ref, None)
    return (None, entity_ref)


def _parse_graph_records(
    records: List[Dict[str, Any]],
    node_keys: List[str],
    edge_keys: Optional[List[str]] = None,
) -> tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Parse raw graph query records into separate node and edge dict lists.

    Parameters
    ----------
    records :
        Raw records from driver.run_query().
    node_keys :
        Keys in each record that correspond to graph nodes (e.g. ['e', 'f']).
    edge_keys :
        Keys in each record that correspond to graph edges (e.g. ['r']).

    Returns
    -------
    (nodes, edges) :
        Two lists of property dicts.
    """
    nodes: List[Dict[str, Any]] = []
    edges: List[Dict[str, Any]] = []
    for rec in records:
        for k in node_keys:
            val = rec.get(k)
            if val and isinstance(val, dict):
                nodes.append(val)
        if edge_keys:
            for k in edge_keys:
                val = rec.get(k)
                if val and isinstance(val, dict):
                    edges.append(val)
    return nodes, edges


# -- 1. temporal_query_executor --------------------------------------------------


async def temporal_query_executor(
    inp: TemporalQueryInput,
    driver: Any,
) -> dict:
    """Query Event, Flight, and FinancialRecord nodes within a date range.

    Builds Cypher dynamically based on which filters are provided.  When
    *entity_name* is supplied the executor matches via RELATES_TO or
    MENTIONED_IN paths; otherwise it returns all matching temporal nodes.
    """
    t0 = time.monotonic()

    try:
        clauses: List[str] = []
        params: Dict[str, Any] = {}

        # Build match clause
        if inp.entity_name:
            clauses.append(
                "MATCH (e:Entity)-[rel]->(t)\n"
                "WHERE t:Event OR t:Flight OR t:FinancialRecord"
            )
            params["entity_name"] = inp.entity_name
            clauses.append("AND toLower(e.name) CONTAINS toLower($entity_name)")
        else:
            clauses.append(
                "MATCH (t)\n"
                "WHERE t:Event OR t:Flight OR t:FinancialRecord"
            )

        # Date range filter
        date_fields = ["t.date", "t.departure_time", "t.date_value", "t.transaction_date"]
        if inp.start_date:
            clauses.append(
                "AND (" + " OR ".join(
                    f"({df} IS NOT NULL AND {df} >= $start_date)" for df in date_fields
                ) + ")"
            )
            params["start_date"] = inp.start_date
        if inp.end_date:
            clauses.append(
                "AND (" + " OR ".join(
                    f"({df} IS NOT NULL AND {df} <= $end_date)" for df in date_fields
                ) + ")"
            )
            params["end_date"] = inp.end_date

        # Entity type filter
        if inp.entity_type:
            clauses.append(f"AND t:{inp.entity_type}")

        # Event type filter
        if inp.event_types:
            clauses.append("AND t.event_type IN $event_types")
            params["event_types"] = inp.event_types

        # Order and limit
        order_by = "ORDER BY coalesce(t.date, t.departure_time, t.date_value, t.transaction_date) ASC"
        clauses.append(order_by)
        clauses.append(f"LIMIT {inp.max_results + 1}")

        query = (
            " ".join(clauses) + "\n"
            "RETURN t, "
            "coalesce(t.date, t.departure_time, t.date_value, t.transaction_date) AS event_date, "
            "labels(t) AS node_labels"
        )
        params["limit"] = inp.max_results + 1

        try:
            records = await driver.run_query(query, params)
        except Exception:
            logger.debug("temporal_query_fallback no_driver_or_graph_error")
            records = []

        timeline: List[TimelineEntry] = []
        for rec in records[:inp.max_results]:
            node = rec.get("t", rec)
            if not isinstance(node, dict):
                continue
            labels = rec.get("node_labels", [])
            if not labels:
                labels = node.get("labels", [node.get("entity_type", "Event")])
            if isinstance(labels, str):
                labels = [labels]

            entry_type = next(
                (l for l in labels if l in ("Event", "Flight", "FinancialRecord")),
                "Event",
            )

            event_date = rec.get("event_date", node.get("date", node.get("departure_time", "")))
            if isinstance(event_date, (DateType,)):
                event_date = event_date.isoformat()
            if not isinstance(event_date, str):
                event_date = str(event_date) if event_date else ""

            timeline.append(
                TimelineEntry(
                    entry_id=_generate_entry_id("evt"),
                    date=event_date,
                    description=node.get("description", node.get("name", node.get("summary", ""))),
                    entity_name=node.get("name", inp.entity_name or ""),
                    entity_type=entry_type,
                    event_type=node.get("event_type", node.get("type", entry_type.lower())),
                    source_chunk_ids=node.get("source_chunk_ids", []),
                    graph_node_id=node.get("entity_id", node.get("graph_id", node.get("node_id", ""))),
                )
            )

        total_events = len(records)
        elapsed = (time.monotonic() - t0) * 1000

        return TemporalQueryOutput(
            timeline=timeline,
            total_events=total_events,
            date_range_start=timeline[0].date if timeline else inp.start_date,
            date_range_end=timeline[-1].date if timeline else inp.end_date,
            query_exec_time_ms=elapsed,
        ).model_dump()

    except Exception as exc:
        logger.warning("temporal_query_error error=%s", exc)
        elapsed = (time.monotonic() - t0) * 1000
        return TemporalQueryOutput(
            timeline=[],
            total_events=0,
            date_range_start=inp.start_date,
            date_range_end=inp.end_date,
            query_exec_time_ms=elapsed,
        ).model_dump()


# -- 2. relationship_path_executor -----------------------------------------------


async def relationship_path_executor(
    inp: RelationshipPathInput,
    driver: Any,
) -> dict:
    """Discover relationship paths between entities in the graph.

    Uses variable-length path matching.  When *target_entity* is None the
    executor finds all entities reachable from *source_entity* within
    *max_depth* hops.
    """
    t0 = time.monotonic()

    try:
        source_id, source_name = _resolve_entity_ref(inp.source_entity)
        params: Dict[str, Any] = {
            "max_depth": inp.max_depth,
            "max_paths": inp.max_paths,
        }

        # Resolve source entity
        if source_id:
            params["source_id"] = source_id
            source_match = "MATCH (src:Entity {entity_id: $source_id})"
        else:
            params["source_name"] = source_name
            source_match = "MATCH (src:Entity) WHERE toLower(src.name) CONTAINS toLower($source_name)"

        # Build relationship type filter
        rel_filter = ""
        if inp.relationship_types:
            rel_types = "|".join(inp.relationship_types)
            rel_filter = f":{rel_types}"
            params["rel_types"] = inp.relationship_types

        if inp.target_entity:
            target_id, target_name = _resolve_entity_ref(inp.target_entity)
            if target_id:
                params["target_id"] = target_id
                target_match = "MATCH (tgt:Entity {entity_id: $target_id})"
            else:
                params["target_name"] = target_name
                target_match = "MATCH (tgt:Entity) WHERE toLower(tgt.name) CONTAINS toLower($target_name)"

            query = (
                f"{source_match}\n"
                f"{target_match}\n"
                f"MATCH p = (src)-[r{rel_filter}*1..$max_depth]-(tgt)\n"
                "WHERE src <> tgt\n"
                "RETURN p, nodes(p) AS path_nodes, relationships(p) AS path_edges\n"
                "LIMIT $max_paths"
            )
        else:
            # Find all reachable entities from source
            query = (
                f"{source_match}\n"
                f"MATCH p = (src)-[r{rel_filter}*1..$max_depth]-(target:Entity)\n"
                "WHERE src <> target\n"
                "RETURN DISTINCT target, p, nodes(p) AS path_nodes, relationships(p) AS path_edges\n"
                "LIMIT $max_paths"
            )

        try:
            records = await driver.run_query(query, params)
        except Exception:
            logger.debug("relationship_path_fallback no_driver_or_graph_error")
            records = []

        paths: List[RelationshipPath] = []
        for rec in records[:inp.max_paths]:
            path_nodes_raw = rec.get("path_nodes", [])
            path_edges_raw = rec.get("path_edges", [])

            parsed_nodes: List[PathNode] = []
            for n in path_nodes_raw:
                if isinstance(n, dict):
                    parsed_nodes.append(
                        PathNode(
                            node_id=n.get("entity_id", n.get("graph_id", n.get("node_id", ""))),
                            name=n.get("name", n.get("entity_id", "")),
                            labels=n.get("labels", [n.get("entity_type", "Entity")]),
                        )
                    )

            parsed_edges: List[PathEdge] = []
            for e in path_edges_raw:
                if isinstance(e, dict):
                    parsed_edges.append(
                        PathEdge(
                            edge_type=e.get("type", e.get("relationship_type", "RELATES_TO")),
                            from_node=e.get("from_node", e.get("start_node", e.get("source", ""))),
                            to_node=e.get("to_node", e.get("end_node", e.get("target", ""))),
                        )
                    )

            paths.append(
                RelationshipPath(
                    nodes=parsed_nodes,
                    edges=parsed_edges,
                    path_length=len(parsed_edges),
                )
            )

        elapsed = (time.monotonic() - t0) * 1000
        return RelationshipPathOutput(
            paths=paths,
            total_paths_found=len(records),
            query_exec_time_ms=elapsed,
        ).model_dump()

    except Exception as exc:
        logger.warning("relationship_path_error error=%s", exc)
        elapsed = (time.monotonic() - t0) * 1000
        return RelationshipPathOutput(
            paths=[],
            total_paths_found=0,
            query_exec_time_ms=elapsed,
        ).model_dump()


# -- 3. passenger_list_executor --------------------------------------------------


async def passenger_list_executor(
    inp: PassengerListInput,
    driver: Any,
) -> dict:
    """Retrieve flight manifests: passengers for a flight or flights for a person.

    When *entity_name* is provided, find all Flight nodes connected to that
    Person and enumerate co-passengers.  When *flight_id* is provided, find
    all Person nodes connected to that Flight.

    The executor issues two queries: one to find matching flights/people and
    a second to enrich each result with co-passenger names.
    """
    t0 = time.monotonic()

    try:
        params: Dict[str, Any] = {"limit": inp.max_results}

        # Build the primary match query
        if inp.flight_id:
            params["flight_id"] = inp.flight_id
            query = (
                "MATCH (f:Flight)\n"
                "WHERE f.flight_id = $flight_id OR f.tail_number = $flight_id "
                "OR f.entity_id = $flight_id\n"
                "MATCH (p:Person)-[r]->(f)\n"
                "RETURN p, f, type(r) AS rel_type\n"
                "LIMIT $limit"
            )
        elif inp.entity_name:
            params["entity_name"] = inp.entity_name
            query = (
                "MATCH (p:Person)\n"
                "WHERE toLower(p.name) CONTAINS toLower($entity_name)\n"
                "MATCH (p)-[r]->(f:Flight)\n"
                "RETURN p, f, type(r) AS rel_type\n"
            )
            if inp.date_range:
                params["start_date"] = inp.date_range[0]
                params["end_date"] = inp.date_range[1]
                query += (
                    "WHERE f.departure_time >= $start_date AND f.departure_time <= $end_date\n"
                )
            query += "LIMIT $limit"
        else:
            raise ValueError("Either entity_name or flight_id must be provided")

        try:
            records = await driver.run_query(query, params)
        except Exception:
            logger.debug("passenger_list_fallback no_driver_or_graph_error")
            records = []

        passengers: List[PassengerInfo] = []
        seen_person_ids: set = set()

        for rec in records[:inp.max_results]:
            person = rec.get("p", {})
            flight = rec.get("f", {})

            if not isinstance(person, dict) or not isinstance(flight, dict):
                continue

            person_id = person.get("entity_id", person.get("graph_id", ""))
            person_name = person.get("name", "")
            flight_id_val = flight.get("flight_id", flight.get("tail_number", flight.get("entity_id", "")))

            # Avoid duplicate entries for same person+flight
            dedup_key = f"{person_id}__{flight_id_val}"
            if dedup_key in seen_person_ids:
                continue
            seen_person_ids.add(dedup_key)

            # Get co-passengers for this flight
            co_passengers: List[str] = []
            try:
                co_query = (
                    "MATCH (cp:Person)-[:FLEW_ON|ON_BOARD|PASSENGER_ON]->(f:Flight)\n"
                    "WHERE f.flight_id = $fid OR f.tail_number = $fid OR f.entity_id = $fid\n"
                    "AND cp.name <> $pname\n"
                    "RETURN cp.name AS co_name\n"
                    "LIMIT 50"
                )
                co_records = await driver.run_query(
                    co_query,
                    {"fid": flight_id_val, "pname": person_name},
                )
                co_passengers = [
                    cr.get("co_name", cr.get("cp.name", ""))
                    for cr in co_records
                    if cr.get("co_name") or cr.get("cp.name", "")
                ]
            except Exception:
                # Co-passenger enrichment is best-effort
                pass

            flight_date = flight.get("departure_time", flight.get("date", ""))
            if isinstance(flight_date, (DateType,)):
                flight_date = flight_date.isoformat()
            if not isinstance(flight_date, str):
                flight_date = str(flight_date) if flight_date else ""

            passengers.append(
                PassengerInfo(
                    person_name=person_name,
                    person_id=person_id,
                    flight_id=flight_id_val,
                    flight_date=flight_date,
                    departure=flight.get("departure", flight.get("origin", "")),
                    arrival=flight.get("arrival", flight.get("destination", "")),
                    aircraft=flight.get("aircraft", flight.get("tail_number", "")),
                    co_passengers=co_passengers,
                )
            )

        elapsed = (time.monotonic() - t0) * 1000
        return PassengerListOutput(
            passengers=passengers,
            total_records=len(records),
            query_exec_time_ms=elapsed,
        ).model_dump()

    except Exception as exc:
        logger.warning("passenger_list_error error=%s", exc)
        elapsed = (time.monotonic() - t0) * 1000
        return PassengerListOutput(
            passengers=[],
            total_records=0,
            query_exec_time_ms=elapsed,
        ).model_dump()


# -- 4. financial_flow_executor --------------------------------------------------


async def financial_flow_executor(
    inp: FinancialFlowInput,
    driver: Any,
) -> dict:
    """Trace money movement to/from an entity across FinancialRecord nodes.

    Finds FinancialRecord nodes linked to the entity via TRANSFERRED_TO,
    PAID, RECEIVED_FROM, or DONATED relationships.  Filters by direction
    (incoming / outgoing / both) and computes total transaction volume.
    """
    t0 = time.monotonic()

    try:
        params: Dict[str, Any] = {
            "entity_name": inp.entity_name,
            "min_amount": inp.min_amount,
            "limit": inp.max_results,
        }

        # Build directional match
        if inp.direction == "outgoing":
            match_clause = (
                "MATCH (e:Entity)-[rel:TRANSFERRED_TO|PAID|DONATED]->(fr:FinancialRecord)\n"
                "MATCH (target:Entity)-[:INVOLVES|RECEIVED]->(fr)"
            )
        elif inp.direction == "incoming":
            match_clause = (
                "MATCH (source:Entity)-[:TRANSFERRED_TO|PAID|DONATED]->(fr:FinancialRecord)\n"
                "MATCH (fr)-[:INVOLVES|TRANSFERRED_TO]->(e:Entity)"
            )
        else:
            match_clause = (
                "MATCH (e:Entity)-[rel]->(fr:FinancialRecord)\n"
                "WHERE type(rel) IN ['TRANSFERRED_TO', 'PAID', 'RECEIVED_FROM', 'DONATED', 'INVOLVES']"
            )

        query = (
            f"{match_clause}\n"
            "WHERE toLower(e.name) CONTAINS toLower($entity_name)\n"
        )

        if inp.direction == "outgoing":
            query += (
                "OPTIONAL MATCH (e)-[:SENT|TRANSFERRED_TO|PAID]->(counterparty:Entity)\n"
            )
        elif inp.direction == "incoming":
            query += (
                "OPTIONAL MATCH (counterparty:Entity)-[:SENT|TRANSFERRED_TO|PAID]->(e)\n"
            )
        else:
            query += (
                "OPTIONAL MATCH (e)-[tx:TRANSFERRED_TO|PAID|RECEIVED_FROM]->(counterparty:Entity)\n"
            )

        query += (
            "WHERE fr.amount IS NOT NULL AND toFloat(fr.amount) >= $min_amount\n"
            "RETURN fr, e, counterparty, "
            "type(rel) AS rel_type, rel.amount AS rel_amount\n"
            "ORDER BY coalesce(fr.date, fr.transaction_date) DESC\n"
            "LIMIT $limit"
        )

        try:
            records = await driver.run_query(query, params)
        except Exception:
            logger.debug("financial_flow_fallback no_driver_or_graph_error")
            records = []

        transactions: List[FinancialTransaction] = []
        total_volume = 0.0

        for rec in records[:inp.max_results]:
            fr = rec.get("fr", {})
            entity = rec.get("e", {})
            counterparty = rec.get("counterparty", {})
            if not isinstance(fr, dict):
                continue

            # Determine direction and parties from the graph context
            from_name = ""
            to_name = ""

            if inp.direction == "outgoing":
                from_name = entity.get("name", inp.entity_name)
                to_name = counterparty.get("name", "") if isinstance(counterparty, dict) else fr.get("recipient", fr.get("to_entity", ""))
            elif inp.direction == "incoming":
                from_name = counterparty.get("name", "") if isinstance(counterparty, dict) else fr.get("sender", fr.get("from_entity", ""))
                to_name = entity.get("name", inp.entity_name)
            else:
                from_name = entity.get("name", inp.entity_name)
                to_name = counterparty.get("name", "") if isinstance(counterparty, dict) else fr.get("recipient", fr.get("to_entity", ""))

            raw_amount = float(
                rec.get("rel_amount")
                or fr.get("amount", 0)
            )
            total_volume += raw_amount

            tx_date = fr.get("date", fr.get("transaction_date", ""))
            if isinstance(tx_date, (DateType,)):
                tx_date = tx_date.isoformat()
            if not isinstance(tx_date, str):
                tx_date = str(tx_date) if tx_date else ""

            transactions.append(
                FinancialTransaction(
                    transaction_id=_generate_entry_id("txn"),
                    from_entity=from_name,
                    to_entity=to_name,
                    amount=raw_amount,
                    currency=fr.get("currency", "USD"),
                    date=tx_date,
                    record_type=fr.get("record_type", fr.get("type", rec.get("rel_type", "transfer"))),
                    source_chunk_ids=fr.get("source_chunk_ids", []),
                    notes=fr.get("notes", fr.get("memo", fr.get("description", ""))),
                )
            )

        elapsed = (time.monotonic() - t0) * 1000
        return FinancialFlowOutput(
            transactions=transactions,
            total_volume=round(total_volume, 2),
            total_transactions=len(records),
            query_exec_time_ms=elapsed,
        ).model_dump()

    except Exception as exc:
        logger.warning("financial_flow_error error=%s", exc)
        elapsed = (time.monotonic() - t0) * 1000
        return FinancialFlowOutput(
            transactions=[],
            total_volume=0.0,
            total_transactions=0,
            query_exec_time_ms=elapsed,
        ).model_dump()


# ============================================================================
# Wiring function
# ============================================================================


def wire_domain_executors(
    registry: Any,
    driver: Any,
) -> None:
    """Register all four Epstein-domain investigation tools on *registry*.

    Each tool is wired as an async executor that takes its validated input
    model and returns a dict (the ``.model_dump()`` of the output model).
    The *driver* must implement the ``GraphDatabaseAdapter`` interface
    (``run_query``, ``run_batch``).

    When *driver* is ``None``, the executors still register but return
    empty / zeroed results — safe for testing without a live graph.

    Parameters
    ----------
    registry :
        A ``ToolRegistry`` instance (or any object with a
        ``register_executor(name, async_callable)`` method).
    driver :
        A ``GraphDatabaseAdapter`` instance or ``None``.
    """
    from functools import partial

    # Wrap each executor so the driver is baked in
    registry.register_executor(
        "temporal_query",
        partial(temporal_query_executor, driver=driver),
    )
    registry.register_executor(
        "relationship_path",
        partial(relationship_path_executor, driver=driver),
    )
    registry.register_executor(
        "passenger_list",
        partial(passenger_list_executor, driver=driver),
    )
    registry.register_executor(
        "financial_flow",
        partial(financial_flow_executor, driver=driver),
    )

    logger.info(
        "domain_executors_wired tools=%s driver_present=%s",
        list(DOMAIN_TOOL_INPUT_SCHEMAS.keys()),
        driver is not None,
    )
