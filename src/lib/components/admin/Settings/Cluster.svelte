<script lang="ts">
	import { getContext, onDestroy, onMount } from 'svelte';
	import type { Writable } from 'svelte/store';
	import type { i18n as i18nType } from 'i18next';
	import { toast } from 'svelte-sonner';
	import relativeTime from 'dayjs/plugin/relativeTime';

	import dayjs, { getDayjsLocale } from '$lib/dayjs';
	import { getAccessToken } from '$lib/stores/session';
	import {
		getClusterStatus,
		syncCluster,
		type ClusterNode,
		type ClusterStatus
	} from '$lib/apis/cluster';

	import AdminSettingRow from './AdminSettingRow.svelte';
	import AdminSettingSection from './AdminSettingSection.svelte';
	import Badge from '$lib/components/common/Badge.svelte';
	import Spinner from '$lib/components/common/Spinner.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import Refresh from '$lib/components/icons/Refresh.svelte';
	import ChevronRight from '$lib/components/icons/ChevronRight.svelte';

	dayjs.extend(relativeTime);

	const i18n: Writable<i18nType> = getContext('i18n');

	const POLL_INTERVAL_MS = 5000;

	const actionButtonClass =
		'text-xs text-base-500 transition-colors hover:text-base-900 disabled:cursor-not-allowed disabled:opacity-50 dark:text-base-500 dark:hover:text-base-0';
	const warningClass =
		'rounded-lg bg-yellow-500/10 px-2 py-1.5 text-[0.6875rem] text-yellow-700 dark:text-yellow-200';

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

	let domainDetails: Record<string, { label: string; description: string }> = {};
	$: domainDetails = {
		models: {
			label: $i18n.t('settings.admin.cluster.models.label'),
			description: $i18n.t('settings.admin.cluster.models.description')
		},
		tool_servers: {
			label: $i18n.t('settings.admin.cluster.toolServers.label'),
			description: $i18n.t('settings.admin.cluster.toolServers.description')
		},
		machines: {
			label: $i18n.t('settings.admin.cluster.machines.label'),
			description: $i18n.t('settings.admin.cluster.machines.description')
		},
		tools: {
			label: $i18n.t('settings.admin.cluster.tools.label'),
			description: $i18n.t('settings.admin.cluster.tools.description')
		},
		functions: {
			label: $i18n.t('settings.admin.cluster.functions.label'),
			description: $i18n.t('settings.admin.cluster.functions.description')
		},
		oauth: {
			label: $i18n.t('settings.admin.cluster.oauth.label'),
			description: $i18n.t('settings.admin.cluster.oauth.description')
		},
		retrieval: {
			label: $i18n.t('settings.admin.cluster.retrieval.label'),
			description: $i18n.t('settings.admin.cluster.retrieval.description')
		},
		audio: {
			label: $i18n.t('settings.admin.cluster.audio.label'),
			description: $i18n.t('settings.admin.cluster.audio.description')
		},
		config: {
			label: $i18n.t('settings.admin.cluster.config.label'),
			description: $i18n.t('settings.admin.cluster.config.description')
		}
	};

	// Relative to the server clock, so a skewed browser clock does not change the result.
	const formatElapsed = (
		timestamp: number | null | undefined,
		serverTime: number,
		withoutSuffix = false
	): string =>
		timestamp
			? dayjs
					.unix(timestamp)
					.locale(getDayjsLocale($i18n.language) ?? 'en')
					.from(dayjs.unix(serverTime), withoutSuffix)
			: '-';

	const formatLatency = (ms: number | null | undefined): string => {
		if (ms === null || ms === undefined) return '-';
		return `${ms < 10 ? ms.toFixed(1) : Math.round(ms)}ms`;
	};

	const shortNodeId = (id: string): string => (id.length > 12 ? id.slice(0, 8) : id);

	const nodeDotClass = (node: ClusterNode): string => {
		if (node.sync_state === 'error' || node.sync_state === 'stale') {
			return 'bg-red-500';
		}
		if (node.status !== 'healthy' || node.sync_state === 'lagging') {
			return 'bg-yellow-500';
		}
		return 'bg-green-500';
	};

	const syncBadgeType = (node: ClusterNode): string => {
		if (node.sync_state === 'synced') return 'success';
		if (node.sync_state === 'lagging') return 'warning';
		return 'error';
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
	$: syncDisabled =
		anySyncing || (status !== null && status.redis_configured && !status.redis_connected);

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

{#snippet dot(color: string)}
	<span class="size-1.5 shrink-0 rounded-full {color}" aria-hidden="true"></span>
{/snippet}

{#snippet metric(label: string, value: string | number, valueClass = '')}
	<div class="flex min-w-0 items-baseline gap-1.5">
		<dt class="truncate">{label}</dt>
		<dd class="tabular-nums {valueClass || 'text-base-900 dark:text-base-200'}">{value}</dd>
	</div>
{/snippet}

<div class="flex flex-col h-full justify-between text-sm">
	<div class="flex-1 min-h-0 overflow-y-auto scrollbar-hover pe-1.5">
		{#if loading && !status}
			<div class="flex h-full justify-center">
				<div class="my-auto">
					<Spinner className="size-5" />
				</div>
			</div>
		{:else if loadError}
			<div class="my-10 text-center text-xs text-base-500 dark:text-base-400">
				{$i18n.t('Unable to load cluster status')}: {loadError}
				<button
					type="button"
					class="ms-2 underline underline-offset-2"
					on:click={() => fetchStatus(false)}>{$i18n.t('Retry')}</button
				>
			</div>
		{:else if status}
			<AdminSettingSection title={$i18n.t('settings.admin.cluster.sections.overview.title')} first>
				<div class="flex min-h-7 flex-wrap items-center justify-between gap-x-4 gap-y-1">
					<div class="flex items-center gap-1.5 text-xs text-base-800 dark:text-base-200">
						{@render dot(status.redis_connected ? 'bg-green-500' : 'bg-base-400 dark:bg-base-600')}
						{status.mode === 'clustered' ? $i18n.t('Clustered') : $i18n.t('Standalone')}
						<span class="text-[0.6875rem] text-base-500 dark:text-base-400">
							{status.redis_connected
								? status.nodes.every((node) => node.pubsub_connected)
									? $i18n.t('Redis Pub/Sub active')
									: $i18n.t('Polling')
								: status.redis_configured
									? $i18n.t('Redis disconnected')
									: $i18n.t('Redis not configured')}
						</span>
					</div>

					<div class="flex items-center gap-2">
						<Tooltip content={$i18n.t('Refresh status')}>
							<button
								type="button"
								disabled={refreshing}
								on:click={() => fetchStatus(false)}
								class="flex size-6 items-center justify-center rounded-lg text-base-400 transition-colors hover:bg-base-1000/5 hover:text-base-900 disabled:pointer-events-none disabled:opacity-50 dark:text-base-600 dark:hover:bg-base-0/5 dark:hover:text-base-0"
								aria-label={$i18n.t('Refresh status')}
							>
								{#if refreshing}
									<Spinner className="size-3.5" />
								{:else}
									<Refresh className="size-3.5" />
								{/if}
							</button>
						</Tooltip>

						<button
							type="button"
							class={actionButtonClass}
							disabled={syncDisabled}
							on:click={() => handleForceSync()}
						>
							{syncingAll ? $i18n.t('Syncing...') : $i18n.t('Force Sync All')}
						</button>
					</div>
				</div>

				<dl
					class="flex flex-wrap items-baseline gap-x-4 gap-y-1 text-xs text-base-500 dark:text-base-400"
				>
					{@render metric(
						$i18n.t('Discovered Nodes'),
						$i18n.t('{{HEALTHY}}/{{TOTAL}} healthy', {
							HEALTHY: status.summary.healthy_nodes,
							TOTAL: status.summary.total_nodes
						})
					)}
					{#if status.summary.lagging_nodes > 0}
						{@render metric(
							$i18n.t('Replication'),
							$i18n.t('{{COUNT}} lagging', { COUNT: status.summary.lagging_nodes }),
							'text-yellow-700 dark:text-yellow-200'
						)}
					{:else if status.summary.degraded_nodes > 0}
						{@render metric(
							$i18n.t('Replication'),
							$i18n.t('{{COUNT}} degraded', { COUNT: status.summary.degraded_nodes }),
							'text-red-700 dark:text-red-200'
						)}
					{:else}
						{@render metric($i18n.t('Replication'), $i18n.t('All synced'))}
					{/if}
					{@render metric($i18n.t('Cluster Revision'), `#${status.cluster_revision}`)}
					<Tooltip
						content={status.last_mutation?.timestamp
							? `${status.last_mutation.reason ?? 'update'} (${(status.last_mutation.domains ?? []).join(', ')})`
							: ''}
					>
						{@render metric(
							$i18n.t('Last Change'),
							formatElapsed(status.last_mutation?.timestamp, status.server_time)
						)}
					</Tooltip>
				</dl>

				{#if showWebsocketHint}
					<div class={warningClass}>
						{$i18n.t(
							'Multiple nodes detected with local WebSocket manager. Set WEBSOCKET_MANAGER=redis for shared Socket.IO sessions and Redis-backed model caches.'
						)}
					</div>
				{/if}

				{#if hasVersionSkew}
					<div class={warningClass}>
						{$i18n.t('Version mismatch across cluster nodes')}: {distinctVersions.join(', ')}
					</div>
				{/if}
			</AdminSettingSection>

			<AdminSettingSection title={$i18n.t('settings.admin.cluster.sections.nodes.title')}>
				{#each status.nodes as node (node.node_id)}
					{@const isExpanded = !!expandedNodes[node.node_id]}
					{@const nodeName = node.hostname || shortNodeId(node.node_id)}
					<div>
						<div class="flex min-h-7 items-center justify-between gap-4">
							<button
								type="button"
								class="flex min-w-0 items-center gap-1.5 text-start text-xs text-base-800 transition-colors hover:text-base-900 dark:text-base-200 dark:hover:text-white"
								aria-expanded={isExpanded}
								on:click={() => toggleNodeExpanded(node.node_id)}
							>
								{@render dot(nodeDotClass(node))}
								<span class="truncate">{nodeName}</span>
								<Badge type={syncBadgeType(node)} content={syncBadgeLabel(node)} />
								{#if node.is_current}
									<Badge type="subtle" content={$i18n.t('This node')} />
								{/if}
								<ChevronRight
									className={`size-3 shrink-0 text-base-400 transition-transform ${isExpanded ? 'rotate-90' : ''}`}
								/>
							</button>

							<button
								type="button"
								class="shrink-0 {actionButtonClass}"
								aria-label={`${$i18n.t('Sync')}: ${nodeName}`}
								disabled={syncDisabled}
								on:click={() => handleForceSync({ targetNodeId: node.node_id, label: nodeName })}
							>
								{syncingNodeId === node.node_id ? $i18n.t('Syncing...') : $i18n.t('Sync')}
							</button>
						</div>

						<div
							class="flex flex-wrap items-center gap-x-3 gap-y-1 text-[0.6875rem] text-base-500 tabular-nums dark:text-base-400"
						>
							<span>v{node.version}</span>
							<span>
								{$i18n.t('Rev')} #{node.replication.applied_revision}
								{#if node.replication.last_sync_duration_ms !== null}
									({formatLatency(node.replication.last_sync_duration_ms)})
								{/if}
							</span>
							<span class="flex items-center gap-1">
								{@render dot(node.db_ok ? 'bg-green-500' : 'bg-red-500')}
								DB {formatLatency(node.db_latency_ms)}
							</span>
							{#if status.redis_configured}
								<span class="flex items-center gap-1">
									{@render dot(node.redis_ok ? 'bg-green-500' : 'bg-red-500')}
									Redis {formatLatency(node.redis_latency_ms)}
								</span>
								<span class="flex items-center gap-1">
									{@render dot(node.pubsub_connected ? 'bg-green-500' : 'bg-yellow-500')}
									{node.pubsub_connected ? $i18n.t('Pub/Sub') : $i18n.t('Polling')}
								</span>
							{/if}
							<span>
								{$i18n.t('Uptime')}
								{formatElapsed(node.started_at, status.server_time, true)}
							</span>
							<span>
								{$i18n.t('Last seen')}
								{formatElapsed(node.last_heartbeat_at, status.server_time)}
							</span>
						</div>

						{#if node.lagging_domains.length > 0}
							<div class="mt-1 text-[0.6875rem] text-yellow-700 dark:text-yellow-200">
								{$i18n.t('Behind')}: {node.lagging_domains
									.map((domain) => domainDetails[domain]?.label ?? domain)
									.join(', ')}
							</div>
						{/if}

						{#if node.replication.last_sync_error}
							<div class="mt-1 break-words text-[0.6875rem] text-red-700 dark:text-red-200">
								{node.replication.last_sync_error}
							</div>
						{/if}

						{#if isExpanded}
							<div class="py-2 ps-3 text-[0.6875rem] text-base-500 dark:text-base-400">
								<dl class="flex flex-wrap items-baseline gap-x-4 gap-y-1">
									{@render metric($i18n.t('Node ID'), node.node_id, 'break-all font-mono')}
									{@render metric($i18n.t('PID'), node.pid)}
									{@render metric($i18n.t('Models cached'), node.caches.models)}
									{@render metric(domainDetails.tool_servers.label, node.caches.tool_servers)}
									{@render metric(domainDetails.machines.label, node.caches.machines)}
									{@render metric($i18n.t('OAuth clients'), node.caches.oauth_clients)}
									{@render metric($i18n.t('Syncs'), node.replication.sync_count)}
								</dl>

								<dl class="mt-2 grid grid-cols-2 gap-x-4 gap-y-1 sm:grid-cols-3">
									{#each status.domains as domain}
										{@const clusterRev = status.domain_revisions?.[domain] ?? 0}
										{@const nodeRev = node.replication.domain_revisions?.[domain] ?? 0}
										{@const behind = nodeRev < clusterRev}
										{@render metric(
											domainDetails[domain]?.label ?? domain,
											behind ? `#${nodeRev} / #${clusterRev}` : `#${nodeRev}`,
											behind ? 'text-yellow-700 dark:text-yellow-200' : ''
										)}
									{/each}
								</dl>
							</div>
						{/if}
					</div>
				{/each}
			</AdminSettingSection>

			<AdminSettingSection title={$i18n.t('settings.admin.cluster.sections.domains.title')}>
				{#each status.domains as domain}
					{@const synced = domainSyncedCount(domain, status)}
					{@const total = status.nodes.length}
					<AdminSettingRow let:labelId description={domainDetails[domain]?.description ?? ''}>
						<svelte:fragment slot="label">
							{domainDetails[domain]?.label ?? domain}
							<span
								class="ms-1.5 text-[0.6875rem] tabular-nums {synced === total
									? 'text-base-500 dark:text-base-400'
									: 'text-yellow-700 dark:text-yellow-200'}"
							>
								#{status?.domain_revisions?.[domain] ?? 0} · {$i18n.t(
									'{{SYNCED}}/{{TOTAL}} synced',
									{ SYNCED: synced, TOTAL: total }
								)}
							</span>
						</svelte:fragment>

						<button
							id={`${labelId}-control`}
							type="button"
							class={actionButtonClass}
							disabled={syncDisabled}
							on:click={() =>
								handleForceSync({
									domains: [domain],
									label: domainDetails[domain]?.label ?? domain
								})}
						>
							{syncingDomain === domain ? $i18n.t('Syncing...') : $i18n.t('Sync')}
						</button>
					</AdminSettingRow>
				{/each}
			</AdminSettingSection>
		{/if}
	</div>
</div>
