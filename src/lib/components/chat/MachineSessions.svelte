<script lang="ts">
	import { getAccessToken } from '$lib/stores/session';
	import { getContext, onMount } from 'svelte';
	import { goto } from '$app/navigation';
	import dayjs from 'dayjs';
	import relativeTime from 'dayjs/plugin/relativeTime';
	import { machineRequest, type MachineTarget } from '$lib/apis/machines';
	import { getChatById } from '$lib/apis/chats';
	import { getFolderById } from '$lib/apis/folders';
	import { isFolderSessionId, isSavedChatId, isTemporaryChatId } from '$lib/utils/chatId';
	import Icon from './FileNav/Icon.svelte';
	import Spinner from '../common/Spinner.svelte';
	import ConfirmDialog from '$lib/components/common/ConfirmDialog.svelte';
	import { withListFocus } from '$lib/utils/listFocus';
	import Stop from '$lib/components/icons/Stop.svelte';
	import { terminalIconName } from '$lib/utils/terminal';

	dayjs.extend(relativeTime);

	/** Lists the user's shells and running commands on a machine, from every chat. */
	export let target: MachineTarget;
	export let label: string;
	export let onClose: () => void;
	const i18n = getContext<any>('i18n');

	type Session = {
		kind: 'shell' | 'command';
		id: string;
		chat_id: string;
		command: string | null;
		pid: number;
		created_at: string;
	};
	type Place = { name: string; href: string | null };

	let sessions: Session[] = [];
	let places: Record<string, Place> = {};
	let error = '';
	let loading = true;
	let stopping: Session | 'all' | null = null;
	let showConfirm = false;
	let listElement: HTMLElement;

	const folderIdOf = (id: string) => id.slice('folder:'.length, id.lastIndexOf(':'));

	const resolvePlace = async (id: string): Promise<Place> => {
		if (!id) return { name: $i18n.t('No chat'), href: null };
		if (isTemporaryChatId(id)) return { name: $i18n.t('Temporary chat'), href: null };
		if (isFolderSessionId(id)) {
			const folderId = folderIdOf(id);
			const folder = await getFolderById(getAccessToken(), folderId).catch(() => null);
			return { name: folder?.name ?? $i18n.t('Folder'), href: `/folders/${folderId}` };
		}
		if (isSavedChatId(id)) {
			const chat = await getChatById(getAccessToken(), id).catch(() => null);
			return chat
				? { name: chat.title || $i18n.t('Untitled'), href: `/c/${id}` }
				: { name: $i18n.t('Deleted chat'), href: null };
		}
		return { name: $i18n.t('Channel'), href: null };
	};

	const refresh = async () => {
		loading = true;
		try {
			sessions = await machineRequest<Session[]>(target, '/sessions');
			error = '';
			const missing = [...new Set(sessions.map((s) => s.chat_id))].filter((id) => !(id in places));
			const resolved = await Promise.all(missing.map(resolvePlace));
			places = { ...places, ...Object.fromEntries(missing.map((id, i) => [id, resolved[i]])) };
		} catch (reason) {
			error = reason instanceof Error ? reason.message : String(reason);
		} finally {
			loading = false;
		}
	};

	const stop = async (list: Session[]) => {
		const results = await Promise.allSettled(
			list.map((session) =>
				machineRequest(target, `/sessions/${session.kind}/${encodeURIComponent(session.id)}`, {
					method: 'DELETE'
				})
			)
		);
		const failed = results.find((result) => result.status === 'rejected');
		if (failed)
			error = String(failed.reason instanceof Error ? failed.reason.message : failed.reason);
		await refresh();
	};

	const open = async (href: string) => {
		onClose();
		await goto(href);
	};

	$: shells = sessions.filter((session) => session.kind === 'shell').length;
	$: commands = sessions.length - shells;

	// A shell shows its foreground program, as its terminal tab does.
	const nameOf = (session: Session) => session.command || $i18n.t('Shell');

	onMount(refresh);
</script>

<section
	bind:this={listElement}
	aria-label={$i18n.t('Sessions on {{name}}', { name: label })}
	class="flex h-full flex-col text-xs text-base-600 dark:text-base-400"
>
	<div class="sr-only" aria-live="polite" aria-atomic="true">
		{#if error}{$i18n.t('Sessions unavailable')} · {error}{/if}
	</div>

	<div class="flex items-center gap-2 px-4 pb-1">
		<div class="flex min-w-0 flex-1 items-center gap-1.5 text-base-500">
			<span class="min-w-0 truncate"
				>{[
					shells && $i18n.t('{{count}} shells', { count: shells }),
					commands && $i18n.t('{{count}} commands', { count: commands })
				]
					.filter(Boolean)
					.join(' · ')}</span
			>
			{#if sessions.length}
				<button
					type="button"
					class="shrink-0 text-base-400 transition hover:text-base-700 dark:text-base-600 dark:hover:text-base-300"
					on:click={() => {
						stopping = 'all';
						showConfirm = true;
					}}>{$i18n.t('Stop all')}</button
				>
			{/if}
		</div>
		<button
			type="button"
			aria-label={$i18n.t('Refresh')}
			data-focus-fallback
			disabled={loading}
			on:click={refresh}
			class="flex size-6 shrink-0 items-center justify-center rounded-lg text-base-500 transition hover:text-base-700 dark:text-base-400 dark:hover:text-base-200 disabled:opacity-50"
		>
			<Icon name="refresh" class="size-3" />
		</button>
	</div>
	<div class="flex flex-1 flex-col px-2 pb-3">
		{#if error}<div class="px-2 py-1.5 break-words">
				{$i18n.t('Sessions unavailable')}
				<span class="text-base-500">· {error}</span>
			</div>{/if}
		{#if !sessions.length && loading}
			<div class="flex justify-center py-3"><Spinner className="size-3.5" /></div>
		{:else if !sessions.length && !error}
			<div
				class="flex flex-1 flex-col items-center justify-center gap-1 px-4 pb-10 text-center text-base-500"
			>
				<Icon name="terminal" class="size-4.5" />
				<div class="mt-1 text-sm text-base-700 dark:text-base-300">
					{$i18n.t('Nothing running')}
				</div>
				<div>
					{$i18n.t(
						'Shells and commands started on this machine show up here, with the chat that started them.'
					)}
				</div>
			</div>
		{:else}
			<ul class="flex flex-col">
				{#each sessions as session (`${session.kind}:${session.id}`)}
					{@const place = places[session.chat_id]}
					<li
						class="group flex h-7 items-center gap-2 rounded-lg ps-2 pe-1 hover:bg-base-50/40 dark:hover:bg-base-800/40"
					>
						<button
							type="button"
							disabled={!place?.href}
							class="flex h-full min-w-0 flex-1 items-center gap-2 text-start disabled:cursor-default"
							title={`${nameOf(session)} · PID ${session.pid} · ${new Date(session.created_at).toLocaleString()}`}
							on:click={() => place?.href && open(place.href)}
						>
							<span class="shrink-0 text-base-500"
								><Icon
									name={terminalIconName((session.command ?? '').trim().split(/\s+/)[0])}
									class="size-3.5"
								/></span
							>
							<span
								class="min-w-0 truncate text-base-800 dark:text-base-200 {session.kind === 'command'
									? 'font-mono'
									: ''}">{nameOf(session)}</span
							>
							<span class="ms-auto max-w-[50%] shrink-0 truncate text-base-500"
								>{place?.name ?? '…'} · {dayjs(session.created_at).fromNow(true)}</span
							>
						</button>
						<button
							type="button"
							aria-label={$i18n.t('Stop {{name}}', { name: nameOf(session) })}
							title={$i18n.t('Stop')}
							data-focus-row={`${session.kind}:${session.id}`}
							class="flex size-6 shrink-0 items-center justify-center rounded-lg text-base-400 opacity-0 transition group-hover:opacity-100 focus-visible:opacity-100 hover:text-base-700 dark:hover:text-base-200"
							on:click={() => {
								stopping = session;
								showConfirm = true;
							}}><Stop className="size-3.5" /></button
						>
					</li>
				{/each}
			</ul>
		{/if}
	</div>
</section>

<ConfirmDialog
	bind:show={showConfirm}
	title={stopping === 'all'
		? $i18n.t('Stop all {{count}}?', { count: sessions.length })
		: stopping?.kind === 'shell'
			? $i18n.t('Stop this shell?')
			: $i18n.t('Stop this command?')}
	message={stopping === 'all'
		? $i18n.t('Every shell and command listed here stops, with everything running in them.')
		: stopping?.kind === 'shell'
			? $i18n.t('The shell and everything running in it stop.')
			: $i18n.t('The command and everything it started stop.')}
	confirmLabel={stopping === 'all' ? $i18n.t('Stop all') : $i18n.t('Stop')}
	onConfirm={() => {
		if (stopping === 'all') stop(sessions);
		else if (stopping) {
			const session = stopping;
			withListFocus(listElement, `${session.kind}:${session.id}`, () => stop([session]));
		}
	}}
/>
