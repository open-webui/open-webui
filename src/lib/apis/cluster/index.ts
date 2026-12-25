import { WEBUI_API_BASE_URL } from '$lib/constants';

export type ClusterSyncDomain =
	| 'models'
	| 'tool_servers'
	| 'machines'
	| 'tools'
	| 'functions'
	| 'oauth'
	| 'retrieval'
	| 'audio'
	| 'config';

export interface ClusterNodeReplication {
	applied_revision: number;
	domain_revisions: Record<string, number>;
	last_sync_at: number | null;
	last_sync_duration_ms: number | null;
	last_sync_reason: string | null;
	last_sync_error: string | null;
	sync_count: number;
}

export interface ClusterNodeCaches {
	models: number;
	tool_servers: number;
	machines: number;
	oauth_clients: number;
	tools: number;
	functions: number;
}

export interface ClusterNode {
	node_id: string;
	hostname: string;
	pid: number;
	version: string;
	deployment_id: string;
	started_at: number;
	last_heartbeat_at: number;
	status: 'healthy' | 'degraded' | 'stale';
	startup_complete: boolean;
	db_ok: boolean;
	db_latency_ms: number | null;
	redis_ok: boolean;
	redis_latency_ms: number | null;
	pubsub_connected: boolean;
	websocket_manager: 'redis' | 'local';
	replication: ClusterNodeReplication;
	caches: ClusterNodeCaches;
	is_current: boolean;
	revision_lag: number;
	lagging_domains: string[];
	sync_state: 'synced' | 'lagging' | 'error' | 'stale';
	heartbeat_age_s: number;
}

export interface ClusterLastMutation {
	revision: number;
	domains: string[];
	source_node_id: string;
	source_hostname: string;
	reason: string | null;
	timestamp: number | null;
}

export interface ClusterSummary {
	total_nodes: number;
	healthy_nodes: number;
	synced_nodes: number;
	lagging_nodes: number;
	degraded_nodes: number;
}

export interface ClusterStatus {
	mode: 'clustered' | 'standalone';
	redis_configured: boolean;
	redis_connected: boolean;
	websocket_manager: 'redis' | 'local';
	current_node_id: string;
	cluster_revision: number;
	domain_revisions: Record<string, number>;
	last_mutation: ClusterLastMutation | null;
	domains: ClusterSyncDomain[];
	heartbeat_interval_s: number;
	node_ttl_s: number;
	summary: ClusterSummary;
	nodes: ClusterNode[];
	server_time: number;
}

export interface ClusterSyncRequest {
	domains?: string[] | null;
	target_node_id?: string | null;
	wait_timeout_s?: number;
}

export interface ClusterSyncResponse {
	status: boolean;
	revision: number;
	domains: string[];
	target_node_id: string | null;
	converged: boolean;
	acknowledged_nodes: number;
	expected_nodes: number;
	elapsed_ms: number;
	cluster: ClusterStatus;
}

export const getClusterStatus = async (token: string = ''): Promise<ClusterStatus> => {
	let error: string | null = null;

	const res = await fetch(`${WEBUI_API_BASE_URL}/cluster/status`, {
		method: 'GET',
		headers: {
			Accept: 'application/json',
			'Content-Type': 'application/json',
			...(token && { Authorization: `Bearer ${token}` })
		}
	})
		.then(async (res) => {
			if (!res.ok) throw await res.json();
			return res.json();
		})
		.catch((err) => {
			console.error(err);
			error = err?.detail ?? 'Failed to load cluster status';
			return null;
		});

	if (error) {
		throw error;
	}

	return res;
};

export const syncCluster = async (
	token: string = '',
	payload: ClusterSyncRequest = {}
): Promise<ClusterSyncResponse> => {
	let error: string | null = null;

	const res = await fetch(`${WEBUI_API_BASE_URL}/cluster/sync`, {
		method: 'POST',
		headers: {
			Accept: 'application/json',
			'Content-Type': 'application/json',
			...(token && { Authorization: `Bearer ${token}` })
		},
		body: JSON.stringify(payload)
	})
		.then(async (res) => {
			if (!res.ok) throw await res.json();
			return res.json();
		})
		.catch((err) => {
			console.error(err);
			error = err?.detail ?? 'Failed to sync cluster';
			return null;
		});

	if (error) {
		throw error;
	}

	return res;
};
