<script lang="ts">
	import { getContext, onDestroy, onMount } from 'svelte';
	import type { Writable } from 'svelte/store';
	import type { i18n as i18nType } from 'i18next';
	import { toast } from 'svelte-sonner';
	import { getAccessToken } from '$lib/stores/session';
	import {
		getClusterStatus,
		syncCluster,
		type ClusterNode,
		type ClusterStatus,
		type ClusterSyncDomain
	} from '$lib/apis/cluster';

	import AdminSettingSection from './AdminSettingSection.svelte';
	import Spinner from '$lib/components/common/Spinner.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import Refresh from '$lib/components/icons/Refresh.svelte';
	import ChevronDown from '$lib/components/icons/ChevronDown.svelte';
	import ChevronRight from '$lib/components/icons/ChevronRight.svelte';

	const i18n: Writable<i18nType> = getContext('i18n');

	const POLL_INTERVAL_MS = 5000;

	let status: ClusterStatus | null = null;
	let loading = true;
	let refreshing = false;
	let requestId = 0;
	let polling = false;
	let loadError: string | null = null;

	let syncingAll = false;
	let syncingNodeId: string | null = null;
	let syncingDomain: string | null = null;
	let expandedNodes: Record<string, boolean> = {};
	let pollTimer: ReturnType<typeof setInterval> | null = null;

	const DOMAIN_LABELS: Record<ClusterSyncDomain, string> = {
		models: 'Models',
		tool_servers: 'Tool Servers',
		machines: 'Machines',
		tools: 'Tools',
		functions: 'Functions',
		oauth: 'OAuth / SSO',
		retrieval: 'Retrieval & RAG',
		audio: 'Audio',
		config: 'Config'
	};

	const DOMAIN_DESCRIPTIONS: Record<ClusterSyncDomain, string> = {
		models: 'Model registry, presets, access grants, and provider model caches',
		tool_servers: 'OpenAPI/MCP tool server specs and OAuth client registrations',
		machines: 'Terminal & machine connection specs and system prompts',
		tools: 'Workspace Python tool modules and tool search embeddings',
		functions: 'Pipes, filters, actions, and function module caches',
		oauth: 'SSO OIDC/OAuth2 provider definitions and MCP OAuth clients',
		retrieval: 'Local embedding/reranking models and external store caches',
		audio: 'Local Whisper speech-to-text model state',
		config: 'General runtime configuration caches'
	};

	const formatRelativeSeconds = (seconds: number | null | undefined): string => {
		if (seconds === null || seconds === undefined || Number.isNaN(seconds)) return '—';
		const s = Math.max(0, Math.round(seconds));
		if (s < 2) return $i18n.t('Just now');
		if (s < 60) return `${s}s`;
		const m = Math.floor(s / 60);
		if (m < 60) return `${m}m`;
		const h = Math.floor(m / 60);
		if (h < 24) return `${h}h ${m % 60}m`;
		const d = Math.floor(h / 24);
		return `${d}d ${h % 24}h`;
	};

	const formatTimestampAge = (ts: number | null | undefined, serverTime: number): string => {
		if (!ts) return '—';
		const age = Math.max(0, serverTime - ts);
		if (age < 2) return $i18n.t('Just now');
		return `${formatRelativeSeconds(age)} ${$i18n.t('ago')}`;
	};

	const formatLatency = (ms: number | null | undefined): string => {
		if (ms === null || ms === undefined) return '—';
		return `${ms < 10 ? ms.toFixed(1) : Math.round(ms)}ms`;
	};

	const shortNodeId = (id: string): string => (id.length > 12 ? id.slice(0, 8) : id);

	const domainLabel = (domain: string): string =>
		DOMAIN_LABELS[domain as ClusterSyncDomain] ?? domain;

	const nodeDotClass = (node: ClusterNode): string => {
		if (node.sync_state === 'error' || node.sync_state === 'stale') {
			return 'bg-red-500';
		}
		if (node.status !== 'healthy' || node.sync_state === 'lagging') {
			return 'bg-amber-500';
		}
		return 'bg-emerald-500';
	};

	const syncBadgeClass = (node: ClusterNode): string => {
		if (node.sync_state === 'synced') {
			return 'bg-emerald-500/10 text-emerald-700 dark:text-emerald-400';
		}
		if (node.sync_state === 'lagging') {
			return 'bg-amber-500/12 text-amber-700 dark:text-amber-400';
		}
		return 'bg-red-500/12 text-red-700 dark:text-red-400';
	};

	const syncBadgeLabel = (node: ClusterNode): string => {
		if (node.sync_state === 'synced') return $i18n.t('Synced');
		if (node.sync_state === 'lagging') {
			return node.revision_lag > 0
				? `${$i18n.t('Lagging')} (-${node.revision_lag})`
				: $i18n.t('Lagging');
		}
		if (node.sync_state === 'stale') return $i18n.t('Stale');
		return $i18n.t('Error');
	};

	const domainSyncedCount = (domain: string, currentStatus: ClusterStatus): number => {
		const targetRev = currentStatus.domain_revisions?.[domain] ?? 0;
		return currentStatus.nodes.filter(
			(node) => (node.replication?.domain_revisions?.[domain] ?? 0) >= targetRev
		).length;
	};

	$: distinctVersions = status
		? [...new Set(status.nodes.map((n) => n.version).filter(Boolean))]
		: [];
	$: hasVersionSkew = distinctVersions.length > 1;
	$: showWebsocketHint =
		status !== null && status.nodes.length > 1 && status.websocket_manager !== 'redis';
	$: anySyncing = syncingAll || syncingNodeId !== null || syncingDomain !== null;

	const fetchStatus = async (silent = false) => {
		if (polling || anySyncing) return;
		polling = true;
		const id = ++requestId;
		if (!silent) {
			refreshing = true;
		}
		try {
			const res = await getClusterStatus(getAccessToken());
			if (id !== requestId) return;
			status = res;
			loadError = null;
		} catch (err) {
			if (id !== requestId) return;
			loadError = `${err}`;
			if (!silent) {
				toast.error(`${err}`);
			}
		} finally {
			loading = false;
			refreshing = false;
			polling = false;
		}
	};

	const handleForceSync = async (options?: {
		domains?: string[];
		targetNodeId?: string;
		label?: string;
	}) => {
		if (anySyncing) return;
		requestId++;

		if (options?.targetNodeId) {
			syncingNodeId = options.targetNodeId;
		} else if (options?.domains?.length === 1) {
			syncingDomain = options.domains[0];
		} else {
			syncingAll = true;
		}

		try {
			const res = await syncCluster(getAccessToken(), {
				domains: options?.domains ?? null,
				target_node_id: options?.targetNodeId ?? null,
				wait_timeout_s: 5.0
			});

			status = res.cluster;
			loadError = null;

			const synced = res.acknowledged_nodes ?? res.cluster.summary.synced_nodes;
			const total = res.expected_nodes ?? res.cluster.summary.total_nodes;
			const duration = Math.round(res.elapsed_ms);

			if (res.converged) {
				toast.success(
					options?.label
						? $i18n.t('Synced {{target}} to rev #{{rev}} in {{ms}}ms', {
								target: options.label,
								rev: res.revision,
								ms: duration
							})
						: $i18n.t('Cluster synced to rev #{{rev}} ({{synced}}/{{total}} nodes in {{ms}}ms)', {
								rev: res.revision,
								synced,
								total,
								ms: duration
							})
				);
			} else {
				toast.warning(
					$i18n.t('Sync broadcast (rev #{{rev}}), {{synced}}/{{total}} nodes converged so far', {
						rev: res.revision,
						synced,
						total
					})
				);
			}
		} catch (err) {
			toast.error(`${err}`);
		} finally {
			syncingAll = false;
			syncingNodeId = null;
			syncingDomain = null;
		}
	};

	const toggleNodeExpanded = (nodeId: string) => {
		expandedNodes = {
			...expandedNodes,
			[nodeId]: !expandedNodes[nodeId]
		};
	};

	onMount(() => {
		fetchStatus(false);
		pollTimer = setInterval(() => {
			if (typeof document !== 'undefined' && document.visibilityState === 'hidden') return;
			if (!anySyncing) {
				fetchStatus(true);
			}
		}, POLL_INTERVAL_MS);
	});

	onDestroy(() => {
		if (pollTimer) {
			clearInterval(pollTimer);
			pollTimer = null;
		}
	});
</script>

<div class="flex flex-col h-full justify-between text-sm">
	<div class="flex-1 min-h-0 overflow-y-auto scrollbar-hover pe-1.5">
		{#if loading && !status}
			<div class="flex h-48 items-center justify-center">
				<Spinner className="size-5" />
			</div>
		{:else if loadError}
			<div
				class="rounded-xl border border-red-500/20 bg-red-500/5 px-4 py-3 text-xs text-red-600 dark:text-red-400"
			>
				<div class="font-medium">{$i18n.t('Unable to load cluster status')}</div>
				<div class="mt-1 opacity-80">{loadError}</div>
				<button
					type="button"
					class="mt-2.5 rounded-lg border border-base-200 px-2.5 py-1 text-xs text-base-800 hover:bg-base-100 dark:border-base-700 dark:text-base-200 dark:hover:bg-base-800"
					on:click={() => fetchStatus(false)}
				>
					{$i18n.t('Retry')}
				</button>
			</div>
		{:else if status}
			<!-- Header & Controls -->
			<AdminSettingSection title={$i18n.t('settings.admin.cluster.sections.overview.title')} first>
				<div class="flex flex-wrap items-center justify-between gap-3">
					<div class="flex flex-wrap items-center gap-2">
						<span
							class="inline-flex items-center gap-1.5 rounded-full px-2 py-0.5 text-[0.6875rem] font-medium {status.redis_connected
								? 'bg-emerald-500/10 text-emerald-700 dark:text-emerald-400'
								: 'bg-base-100 text-base-600 dark:bg-base-0/8 dark:text-base-300'}"
						>
							<span
								class="size-1.5 rounded-full {status.redis_connected
									? 'bg-emerald-500'
									: 'bg-base-400'}"
							></span>
							{status.mode === 'clustered' ? $i18n.t('Clustered') : $i18n.t('Standalone')}
						</span>

						<span class="text-[0.6875rem] text-base-500 dark:text-base-400 tabular-nums">
							{status.redis_connected
								? status.nodes.every((node) => node.pubsub_connected)
									? $i18n.t('Redis Pub/Sub active')
									: $i18n.t('Polling')
								: status.redis_configured
									? $i18n.t('Redis disconnected')
									: $i18n.t('Redis not configured')}
						</span>
					</div>

					<div class="flex items-center gap-1.5">
						<Tooltip content={$i18n.t('Refresh status')}>
							<button
								type="button"
								disabled={refreshing}
								on:click={() => fetchStatus(false)}
								class="inline-flex h-7 w-7 items-center justify-center rounded-lg border border-base-100 bg-base-50/50 text-base-600 transition hover:bg-base-100 hover:text-base-900 disabled:opacity-50 dark:border-base-0/[0.06] dark:bg-base-0/[0.03] dark:text-base-400 dark:hover:bg-base-0/[0.07] dark:hover:text-base-100"
								aria-label={$i18n.t('Refresh status')}
							>
								<Refresh className="size-3.5 {refreshing ? 'animate-spin' : ''}" />
							</button>
						</Tooltip>

						<button
							type="button"
							disabled={anySyncing || (status.redis_configured && !status.redis_connected)}
							on:click={() => handleForceSync()}
							class="inline-flex h-7 items-center gap-1.5 rounded-lg bg-base-900 px-3 text-xs font-medium text-base-0 transition hover:bg-base-800 disabled:opacity-50 dark:bg-base-0 dark:text-base-950 dark:hover:bg-base-200"
						>
							{#if syncingAll}
								<Spinner className="size-3" />
								<span>{$i18n.t('Syncing...')}</span>
							{:else}
								<Refresh className="size-3" />
								<span>{$i18n.t('Force Sync All')}</span>
							{/if}
						</button>
					</div>
				</div>

				<!-- Summary Metrics Strip -->
				<dl
					class="mt-2 grid grid-cols-2 gap-3 rounded-xl border border-base-100/80 bg-base-50/40 px-3.5 py-2.5 sm:grid-cols-4 dark:border-base-0/[0.06] dark:bg-base-0/[0.02]"
				>
					<div>
						<dt class="text-[0.6875rem] text-base-500 dark:text-base-400">
							{$i18n.t('Discovered Nodes')}
						</dt>
						<dd class="mt-0.5 text-sm font-medium text-base-900 dark:text-base-100 tabular-nums">
							{status.summary.healthy_nodes} / {status.summary.total_nodes}
							<span class="text-[0.6875rem] font-normal text-base-500 dark:text-base-400">
								{$i18n.t('healthy')}
							</span>
						</dd>
					</div>

					<div>
						<dt class="text-[0.6875rem] text-base-500 dark:text-base-400">
							{$i18n.t('Replication')}
						</dt>
						<dd class="mt-0.5 text-sm font-medium tabular-nums">
							{#if status.summary.lagging_nodes === 0 && status.summary.degraded_nodes === 0}
								<span class="text-emerald-600 dark:text-emerald-400">
									{$i18n.t('All synced')}
								</span>
							{:else if status.summary.lagging_nodes > 0}
								<span class="text-amber-600 dark:text-amber-400">
									{status.summary.lagging_nodes}
									{$i18n.t('lagging')}
								</span>
							{:else}
								<span class="text-red-600 dark:text-red-400">
									{status.summary.degraded_nodes}
									{$i18n.t('degraded')}
								</span>
							{/if}
						</dd>
					</div>

					<div>
						<dt class="text-[0.6875rem] text-base-500 dark:text-base-400">
							{$i18n.t('Cluster Revision')}
						</dt>
						<dd class="mt-0.5 text-sm font-medium text-base-900 dark:text-base-100 tabular-nums">
							#{status.cluster_revision}
						</dd>
					</div>

					<div>
						<dt class="text-[0.6875rem] text-base-500 dark:text-base-400">
							{$i18n.t('Last Change')}
						</dt>
						<dd
							class="mt-0.5 truncate text-xs font-medium text-base-800 dark:text-base-200 tabular-nums"
						>
							{#if status.last_mutation?.timestamp}
								<Tooltip
									content={`${status.last_mutation.reason ?? 'update'} (${(status.last_mutation.domains ?? []).join(', ')})`}
								>
									<span
										>{formatTimestampAge(status.last_mutation.timestamp, status.server_time)}</span
									>
								</Tooltip>
							{:else}
								<span class="text-base-400">—</span>
							{/if}
						</dd>
					</div>
				</dl>

				{#if showWebsocketHint}
					<div
						class="mt-1.5 rounded-lg border border-amber-500/20 bg-amber-500/8 px-3 py-2 text-[0.6875rem] text-amber-800 dark:text-amber-300"
					>
						{$i18n.t(
							'Multiple nodes detected with local WebSocket manager. Set WEBSOCKET_MANAGER=redis for shared Socket.IO sessions and Redis-backed model caches.'
						)}
					</div>
				{/if}

				{#if hasVersionSkew}
					<div
						class="mt-1.5 rounded-lg border border-amber-500/20 bg-amber-500/8 px-3 py-2 text-[0.6875rem] text-amber-800 dark:text-amber-300"
					>
						{$i18n.t('Version mismatch across cluster nodes')}: {distinctVersions.join(', ')}
					</div>
				{/if}
			</AdminSettingSection>

			<!-- Discovered Nodes -->
			<AdminSettingSection title={$i18n.t('settings.admin.cluster.sections.nodes.title')}>
				<div class="flex flex-col gap-2">
					{#each status.nodes as node (node.node_id)}
						{@const isExpanded = !!expandedNodes[node.node_id]}
						<div
							class="rounded-xl border border-base-100/80 bg-base-0 transition dark:border-base-0/[0.06] dark:bg-base-0/[0.02]"
						>
							<div class="flex items-start justify-between gap-3 px-3.5 py-2.5">
								<button
									type="button"
									on:click={() => toggleNodeExpanded(node.node_id)}
									class="flex min-w-0 flex-1 items-start gap-2.5 text-left"
									aria-expanded={isExpanded}
								>
									<span class="mt-1 shrink-0 text-base-400">
										{#if isExpanded}
											<ChevronDown className="size-3" strokeWidth="2" />
										{:else}
											<ChevronRight className="size-3" strokeWidth="2" />
										{/if}
									</span>

									<div class="min-w-0 flex-1">
										<div class="flex flex-wrap items-center gap-1.5">
											<span class="relative flex size-2 shrink-0">
												{#if node.status === 'healthy' && node.sync_state === 'synced'}
													<span
														class="absolute inline-flex h-full w-full animate-ping rounded-full bg-emerald-400 opacity-50"
													></span>
												{/if}
												<span class="relative inline-flex size-2 rounded-full {nodeDotClass(node)}"
												></span>
											</span>

											<span class="truncate text-xs font-medium text-base-900 dark:text-base-100">
												{node.hostname || shortNodeId(node.node_id)}
											</span>

											{#if node.is_current}
												<span
													class="rounded-full bg-base-100 px-1.5 py-0.5 text-[0.625rem] leading-none text-base-600 dark:bg-base-0/8 dark:text-base-300"
												>
													{$i18n.t('This node')}
												</span>
											{/if}

											<span
												class="rounded-full px-1.5 py-0.5 text-[0.625rem] font-medium leading-none tabular-nums {syncBadgeClass(
													node
												)}"
											>
												{syncBadgeLabel(node)}
											</span>

											<Tooltip content={`Node ID: ${node.node_id} · PID ${node.pid}`}>
												<span class="font-mono text-[0.625rem] text-base-400 dark:text-base-500">
													{shortNodeId(node.node_id)}
												</span>
											</Tooltip>

											<span
												class="rounded-full bg-base-100/80 px-1.5 py-0.5 text-[0.625rem] leading-none text-base-500 dark:bg-base-0/[0.05] dark:text-base-400"
											>
												v{node.version}
											</span>
										</div>

										<!-- Telemetry sub-row -->
										<div
											class="mt-1.5 flex flex-wrap items-center gap-x-3 gap-y-1 text-[0.6875rem] text-base-500 dark:text-base-400 tabular-nums"
										>
											<span>
												{$i18n.t('Rev')} #{node.replication.applied_revision}
												{#if node.replication.last_sync_duration_ms !== null}
													<span class="opacity-70">
														({formatLatency(node.replication.last_sync_duration_ms)})
													</span>
												{/if}
											</span>

											<span class="inline-flex items-center gap-1">
												<span
													class="size-1.5 rounded-full {node.db_ok
														? 'bg-emerald-500'
														: 'bg-red-500'}"
												></span>
												DB {formatLatency(node.db_latency_ms)}
											</span>

											{#if status.redis_configured}
												<span class="inline-flex items-center gap-1">
													<span
														class="size-1.5 rounded-full {node.redis_ok
															? 'bg-emerald-500'
															: 'bg-red-500'}"
													></span>
													Redis {formatLatency(node.redis_latency_ms)}
												</span>

												<span class="inline-flex items-center gap-1">
													<span
														class="size-1.5 rounded-full {node.pubsub_connected
															? 'bg-emerald-500'
															: 'bg-amber-500'}"
													></span>
													{node.pubsub_connected ? $i18n.t('Pub/Sub') : $i18n.t('Polling')}
												</span>
											{/if}

											<span>
												{$i18n.t('Up')}
												{formatRelativeSeconds(status.server_time - node.started_at)}
											</span>

											<span>
												{$i18n.t('Seen')}
												{formatTimestampAge(node.last_heartbeat_at, status.server_time)}
											</span>
										</div>

										{#if node.lagging_domains.length > 0}
											<div class="mt-1.5 flex flex-wrap items-center gap-1">
												<span class="text-[0.625rem] text-amber-600 dark:text-amber-400">
													{$i18n.t('Behind')}:
												</span>
												{#each node.lagging_domains as domain}
													<span
														class="rounded-full bg-amber-500/12 px-1.5 py-0.5 text-[0.625rem] leading-none text-amber-700 dark:text-amber-400"
													>
														{domainLabel(domain)}
													</span>
												{/each}
											</div>
										{/if}

										{#if node.replication.last_sync_error}
											<div
												class="mt-1.5 rounded-md bg-red-500/8 px-2 py-1 text-[0.6875rem] text-red-600 dark:text-red-400"
											>
												{node.replication.last_sync_error}
											</div>
										{/if}
									</div>
								</button>

								<button
									type="button"
									disabled={anySyncing || (status.redis_configured && !status.redis_connected)}
									on:click={() =>
										handleForceSync({
											targetNodeId: node.node_id,
											label: node.hostname || shortNodeId(node.node_id)
										})}
									class="shrink-0 rounded-lg border border-base-100 bg-base-50/50 px-2.5 py-1 text-[0.6875rem] text-base-600 transition hover:bg-base-100 hover:text-base-900 disabled:opacity-50 dark:border-base-0/[0.06] dark:bg-base-0/[0.03] dark:text-base-300 dark:hover:bg-base-0/[0.08] dark:hover:text-base-0"
								>
									{#if syncingNodeId === node.node_id}
										<span class="inline-flex items-center gap-1">
											<Spinner className="size-3" />
											{$i18n.t('Syncing')}
										</span>
									{:else}
										{$i18n.t('Sync')}
									{/if}
								</button>
							</div>

							{#if isExpanded}
								<div
									class="border-t border-base-100/70 bg-base-50/30 px-4 py-3 text-[0.6875rem] dark:border-base-0/[0.05] dark:bg-base-0/[0.015]"
								>
									<div
										class="flex flex-wrap gap-x-4 gap-y-1 text-base-500 dark:text-base-400 tabular-nums"
									>
										<span
											>PID: <strong class="font-medium text-base-800 dark:text-base-200"
												>{node.pid}</strong
											></span
										>
										<span>
											{$i18n.t('Models cached')}:
											<strong class="font-medium text-base-800 dark:text-base-200"
												>{node.caches.models}</strong
											>
										</span>
										<span>
											{$i18n.t('Tool servers')}:
											<strong class="font-medium text-base-800 dark:text-base-200"
												>{node.caches.tool_servers}</strong
											>
										</span>
										<span>
											{$i18n.t('Machines')}:
											<strong class="font-medium text-base-800 dark:text-base-200"
												>{node.caches.machines}</strong
											>
										</span>
										<span>
											{$i18n.t('OAuth clients')}:
											<strong class="font-medium text-base-800 dark:text-base-200"
												>{node.caches.oauth_clients}</strong
											>
										</span>
										<span>
											{$i18n.t('Syncs')}:
											<strong class="font-medium text-base-800 dark:text-base-200"
												>{node.replication.sync_count}</strong
											>
										</span>
									</div>

									<div class="mt-2.5 grid grid-cols-2 gap-1.5 sm:grid-cols-3">
										{#each status.domains as domain}
											{@const clusterRev = status.domain_revisions?.[domain] ?? 0}
											{@const nodeRev = node.replication.domain_revisions?.[domain] ?? 0}
											{@const behind = nodeRev < clusterRev}
											<div
												class="flex items-center justify-between rounded-lg border border-base-100/70 bg-base-0/70 px-2.5 py-1 tabular-nums dark:border-base-0/[0.05] dark:bg-base-0/[0.02]"
											>
												<span class="truncate text-base-700 dark:text-base-300">
													{domainLabel(domain)}
												</span>
												<span
													class="ms-2 shrink-0 {behind
														? 'font-medium text-amber-600 dark:text-amber-400'
														: 'text-base-500 dark:text-base-400'}"
												>
													#{nodeRev}{behind ? ` / #${clusterRev}` : ''}
												</span>
											</div>
										{/each}
									</div>
								</div>
							{/if}
						</div>
					{/each}
				</div>
			</AdminSettingSection>

			<!-- Per-Domain Quick Sync -->
			<AdminSettingSection title={$i18n.t('settings.admin.cluster.sections.domains.title')}>
				<div class="flex flex-col divide-y divide-base-100/70 dark:divide-base-0/[0.05]">
					{#each status.domains as domain}
						{@const synced = domainSyncedCount(domain, status)}
						{@const total = status.nodes.length}
						{@const rev = status.domain_revisions?.[domain] ?? 0}
						<div class="flex items-center justify-between gap-3 py-2 text-xs">
							<div class="min-w-0 flex-1">
								<div class="flex items-center gap-2">
									<span class="font-medium text-base-900 dark:text-base-100">
										{domainLabel(domain)}
									</span>
									<span
										class="rounded-full bg-base-100/80 px-1.5 py-0.5 text-[0.625rem] leading-none text-base-500 tabular-nums dark:bg-base-0/[0.06] dark:text-base-400"
									>
										rev #{rev}
									</span>
									<span
										class="text-[0.6875rem] tabular-nums {synced === total
											? 'text-emerald-600 dark:text-emerald-400'
											: 'text-amber-600 dark:text-amber-400'}"
									>
										{synced}/{total}
										{$i18n.t('synced')}
									</span>
								</div>
								<div class="mt-0.5 truncate text-[0.6875rem] text-base-500 dark:text-base-400">
									{DOMAIN_DESCRIPTIONS[domain] ?? ''}
								</div>
							</div>

							<button
								type="button"
								disabled={anySyncing || (status.redis_configured && !status.redis_connected)}
								on:click={() =>
									handleForceSync({
										domains: [domain],
										label: domainLabel(domain)
									})}
								class="shrink-0 text-xs text-base-500 transition-colors hover:text-base-900 disabled:opacity-50 dark:text-base-400 dark:hover:text-base-0"
							>
								{#if syncingDomain === domain}
									<Spinner className="size-3.5" />
								{:else}
									{$i18n.t('Sync')}
								{/if}
							</button>
						</div>
					{/each}
				</div>
			</AdminSettingSection>
		{/if}
	</div>
</div>
