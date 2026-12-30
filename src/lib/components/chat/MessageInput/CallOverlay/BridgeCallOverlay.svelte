<script lang="ts">
	import { getAccessToken } from '$lib/stores/session';
	import { createEventDispatcher, getContext, onMount } from 'svelte';
	import { settings, voiceCall } from '$lib/stores';
	import type { RealtimeCall } from '$lib/utils/realtime';
	import Spinner from '$lib/components/common/Spinner.svelte';
	import VoiceOrb from './VoiceOrb.svelte';
	import MinimizeButton from './MinimizeButton.svelte';
	import VoiceAvatar from './VoiceAvatar.svelte';
	import { getChatContext } from '$lib/components/chat/context';

	const { models } = getChatContext();

	export let bridge: RealtimeCall;
	export let modelId = '';
	/** Show the call as one row: a small picture, the status, mute and end. */
	export let minimized = false;
	/** Bound by the window: the least height, in pixels, that the full layout fits in. */
	export let minHeight = 184;
	/** Bound by the window: whether the call shows an avatar, in any layout. */
	export let hasAvatar = false;
	/** Bound by the window: the avatar is shown by itself, with the controls over it on hover. */
	export let windowless = false;
	$: minHeight = bridge.error ? 300 : 184;
	let failedAvatar = '';
	let avatarView: VoiceAvatar;
	$: bridge.animationPlayer = (name) =>
		showAvatar ? (avatarView?.playAnimation(name) ?? 'unavailable') : 'unavailable';
	let readyAvatar = '';
	$: avatar = ($models ?? []).find((model) => model.id === modelId)?.info?.meta?.voice_avatar;
	$: showAvatar = !!avatar?.file_id && failedAvatar !== avatar.file_id;
	$: hasAvatar = showAvatar;
	$: windowless = showAvatar && !bridge.error && !minimized;

	const i18n = getContext<any>('i18n');
	const dispatch = createEventDispatcher();
	$: unavailable = !bridge.connected;
	$: status = bridge.error
		? $i18n.t('Call disconnected')
		: bridge.connecting
			? $i18n.t('Connecting...')
			: bridge.approval
				? $i18n.t('Waiting for approval')
				: bridge.speaking
					? $i18n.t('Speaking')
					: bridge.muted
						? $i18n.t('Microphone off')
						: $i18n.t('Listening');

	const endCall = () => {
		bridge.end();
		voiceCall.set(false);
		dispatch('close');
	};

	onMount(() => {
		const handleKeydown = (event: KeyboardEvent) => {
			const target = event.target as HTMLElement;
			if (
				event.key.toLowerCase() === 'm' &&
				$settings?.keyboardShortcuts !== false &&
				!event.repeat &&
				!event.metaKey &&
				!event.ctrlKey &&
				!event.altKey &&
				!target.closest('input, textarea, select, [contenteditable="true"], [role="textbox"]') &&
				bridge.connected
			) {
				event.preventDefault();
				bridge.mute();
			}
		};
		document.addEventListener('keydown', handleKeydown);
		return () => {
			document.removeEventListener('keydown', handleKeydown);
			bridge.animationPlayer = undefined;
		};
	});
</script>

<div
	class="bridge-call"
	class:avatar-call={showAvatar}
	class:minimized
	class:relative={windowless}
	class:windowless
>
	{#if windowless && bridge.muted}
		<div
			class="pointer-events-none absolute end-3 top-2 flex size-7 items-center justify-center rounded-full border border-base-100 bg-base-0/90 text-base-700 dark:border-base-800 dark:bg-base-850/90 dark:text-base-200"
			aria-hidden="true"
		>
			<svg class="size-4" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5">
				<path
					stroke-linecap="round"
					stroke-linejoin="round"
					d="M12 15.75a3 3 0 0 0 3-3V4.5a3 3 0 0 0-6 0v8.25a3 3 0 0 0 3 3Zm-6-4.5v1.5a6 6 0 0 0 12 0v-1.5M12 18.75v3M9 21.75h6"
				/>
				<path stroke-linecap="round" d="m3 3 18 18" />
			</svg>
		</div>
	{/if}
	<div class="sr-only" aria-live="polite" aria-atomic="true">{bridge.error ?? ''}</div>

	<div class="call-stage">
		<div class="picture">
			<button
				type="button"
				class="orb-button"
				class:avatar-button={showAvatar}
				disabled={!showAvatar && !bridge.speaking}
				aria-disabled={!bridge.speaking}
				aria-label={$i18n.t('Stop speaking')}
				on:click={() => {
					if (bridge.speaking) bridge.stopSpeaking();
				}}
			>
				{#if showAvatar && avatar}
					{@const selectedAvatar = avatar}
					{#key selectedAvatar.file_id}
						<div
							class="avatar-content"
							class:unavailable-avatar={unavailable}
							class:loading-avatar={readyAvatar !== selectedAvatar.file_id}
						>
							<VoiceAvatar
								bind:this={avatarView}
								interruption={bridge.animationInterruption}
								config={selectedAvatar}
								speaking={bridge.playbackActive && !unavailable}
								listening={bridge.userSpeaking && !bridge.muted && !unavailable}
								level={bridge.outputLevel}
								active={!unavailable}
								on:ready={() => {
									readyAvatar = selectedAvatar.file_id;
								}}
								on:error={() => {
									failedAvatar = selectedAvatar.file_id;
								}}
							/>
						</div>
					{/key}
					{#if readyAvatar !== selectedAvatar.file_id}
						<div class="avatar-loading" role="status">
							<Spinner className="size-6 text-base-400 dark:text-base-500" />
							<span class="sr-only">{$i18n.t('Loading avatar...')}</span>
						</div>
					{/if}
				{:else}
					<VoiceOrb
						speaking={bridge.speaking && !unavailable}
						level={unavailable
							? 0
							: bridge.speaking
								? bridge.outputLevel
								: bridge.muted
									? 0
									: bridge.inputLevel}
						muted={unavailable || (bridge.muted && !bridge.speaking)}
					/>
				{/if}
			</button>
		</div>

		{#if bridge.error && !minimized}
			<div class="call-error">
				<p>{bridge.error}</p>
				<button type="button" class="text-action" on:click={() => bridge.connect(getAccessToken())}>
					{$i18n.t('Retry')}
				</button>
			</div>
		{/if}
	</div>

	<footer>
		<div
			class="call-status {!windowless
				? ''
				: bridge.connecting || bridge.approval
					? 'absolute bottom-14 left-1/2 -translate-x-1/2 rounded-full border border-base-100 bg-base-0/90 px-2.5 py-1 whitespace-nowrap dark:border-base-800 dark:bg-base-850/90'
					: 'sr-only'}"
			role="status"
			aria-live="polite"
			aria-atomic="true"
		>
			<p class="status-label">
				{#if bridge.connecting}<span class="connecting-dot" aria-hidden="true"></span>{/if}
				{status}
			</p>
			<p class="status-hint">
				{#if bridge.speaking}
					{bridge.muted ? $i18n.t('Microphone off') : $i18n.t('Tap to interrupt')}
				{:else if bridge.muted && bridge.connected}
					{$i18n.t('Unmute to continue')}
				{/if}
			</p>
		</div>

		<div
			class="call-controls {windowless
				? 'call-chrome absolute bottom-2 left-1/2 -translate-x-1/2 rounded-full border border-base-100 bg-base-0/90 p-1 shadow-sm backdrop-blur-xl dark:border-base-800 dark:bg-base-850/90'
				: ''}"
		>
			<button
				type="button"
				class="call-control"
				class:is-muted={bridge.muted}
				aria-label={bridge.muted ? $i18n.t('Unmute') : $i18n.t('Mute')}
				aria-pressed={bridge.muted}
				title={`${bridge.muted ? $i18n.t('Unmute') : $i18n.t('Mute')} (M)`}
				disabled={unavailable}
				on:click={() => bridge.mute()}
			>
				<svg
					viewBox="0 0 24 24"
					fill="none"
					stroke="currentColor"
					stroke-width="1.5"
					aria-hidden="true"
				>
					<path
						stroke-linecap="round"
						stroke-linejoin="round"
						d="M12 15.75a3 3 0 0 0 3-3V4.5a3 3 0 0 0-6 0v8.25a3 3 0 0 0 3 3Zm-6-4.5v1.5a6 6 0 0 0 12 0v-1.5M12 18.75v3M9 21.75h6"
					/>
					{#if bridge.muted}<path stroke-linecap="round" d="m3 3 18 18" />{/if}
				</svg>
			</button>
			<button
				type="button"
				class="call-control"
				aria-label={$i18n.t('End call')}
				title={$i18n.t('End call')}
				on:click={endCall}
			>
				<svg
					viewBox="0 0 24 24"
					fill="none"
					stroke="currentColor"
					stroke-width="1.5"
					aria-hidden="true"
				>
					<path
						stroke-linecap="round"
						stroke-linejoin="round"
						d="M3.3 15.4c-.8.3-1.7-.3-1.7-1.2v-2.1c0-.8.3-1.5 1-1.9 5.5-3.5 13.3-3.5 18.8 0 .7.4 1 1.1 1 1.9v2.1c0 .9-.9 1.5-1.7 1.2l-4-1.4a1.3 1.3 0 0 1-.9-1.2v-1.3a15 15 0 0 0-7.6 0v1.3c0 .5-.4 1-.9 1.2Z"
					/>
				</svg>
			</button>
			<MinimizeButton {minimized} className="call-control" on:click={() => dispatch('toggle')} />
		</div>
	</footer>
</div>

<style>
	.bridge-call {
		flex: 1 1 auto;
		min-height: 0;
		display: flex;
		flex-direction: column;
		width: 100%;
		padding: 0 12px 12px;
		color: var(--color-base-900);
	}

	:global(.dark) .bridge-call {
		color: var(--color-base-100);
	}
	.call-stage {
		flex: 1 1 auto;
		min-height: 0;
		display: flex;
		flex-direction: column;
		align-items: center;
		justify-content: center;
		padding-bottom: 8px;
	}
	/* The orb takes half of the space it is in, up to a limit. */
	.picture {
		flex: 1 1 136px;
		min-height: 80px;
		width: 100%;
		display: flex;
		align-items: center;
		justify-content: center;
		container-type: size;
	}
	.avatar-call .picture {
		flex-basis: 288px;
	}
	.orb-button {
		--voice-orb-size: min(50cqmin, 192px);
		flex-shrink: 0;
		padding: 12px;
		border-radius: 50%;
	}
	.avatar-call {
		padding-inline: 0;
	}
	.avatar-call .call-stage {
		padding-top: 0;
	}
	.avatar-call footer {
		padding-inline: 12px;
	}
	.avatar-button {
		width: 100%;
		height: 100%;
		position: relative;
		padding: 0;
		border-radius: 16px;
		overflow: hidden;
	}
	.avatar-content {
		position: absolute;
		inset: 0;
		width: 100%;
		height: 100%;
		transition: opacity 240ms ease;
	}
	.unavailable-avatar {
		opacity: 0.35;
	}
	.loading-avatar {
		opacity: 0;
	}
	.avatar-loading {
		position: absolute;
		inset: 0;
		display: grid;
		place-items: center;
	}
	.orb-button:disabled {
		cursor: default;
	}
	.call-status {
		min-width: 0;
		padding-inline-start: 4px;
	}

	.status-label {
		display: flex;
		align-items: center;
		gap: 6px;
		font-size: 13px;
		line-height: 18px;
		font-weight: 400;
	}

	.status-hint {
		color: var(--color-base-500);
		font-size: 11px;
		line-height: 14px;
	}
	:global(.dark) .status-hint {
		color: var(--color-base-400);
	}
	.connecting-dot {
		flex-shrink: 0;
		width: 5px;
		height: 5px;
		border-radius: 50%;
		background: currentColor;
	}
	.connecting-dot {
		animation: pulse 1.4s ease-in-out infinite;
	}
	.call-error {
		flex-shrink: 0;
		max-width: 260px;
		margin-top: 8px;
		text-align: center;
		font-size: 12px;
		line-height: 18px;
	}
	footer {
		flex-shrink: 0;
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: 8px;
	}

	.text-action {
		min-height: 32px;
		text-align: start;
		font-size: 12px;
		font-weight: 500;
		text-underline-offset: 3px;
	}
	.text-action:hover {
		text-decoration: underline;
	}
	.call-controls {
		flex-shrink: 0;
		display: flex;
		align-items: center;
		gap: 2px;
	}
	.call-controls :global(.call-control) {
		display: flex;
		align-items: center;
		justify-content: center;
		width: 32px;
		height: 32px;
		border-radius: 8px;
		color: var(--color-base-500);
		transition:
			background 160ms ease,
			color 160ms ease;
	}
	.call-control svg {
		width: 16px;
		height: 16px;
	}
	.call-controls :global(.call-control:hover),
	.call-controls :global(.call-control.is-muted) {
		background: var(--color-base-100);
		color: var(--color-base-900);
	}
	:global(.dark) .call-controls :global(.call-control) {
		color: var(--color-base-400);
	}
	:global(.dark) .call-controls :global(.call-control:hover),
	:global(.dark) .call-controls :global(.call-control.is-muted) {
		background: var(--color-base-800);
		color: var(--color-base-50);
	}
	.minimized {
		flex: none;
		flex-direction: row;
		align-items: center;
		gap: 10px;
		padding: 0;
	}
	.minimized .call-stage {
		flex: none;
		padding: 0;
	}
	.minimized .picture {
		flex: none;
		width: 32px;
		height: 32px;
		min-height: 0;
	}
	.minimized .orb-button {
		--voice-orb-size: 32px;
		padding: 0;
	}
	.minimized footer {
		flex: 1;
		min-width: 0;
		padding: 0;
	}
	.minimized .call-status {
		padding: 0;
	}
	.minimized .status-label {
		white-space: nowrap;
	}
	.minimized .status-hint {
		display: none;
	}
	.minimized .call-controls :global(.call-control) {
		border-radius: 999px;
	}
	.windowless {
		padding: 0;
	}
	.windowless .call-stage {
		padding: 0;
	}
	.windowless .call-status:not(:global(.sr-only)) {
		padding: 4px 10px;
	}
	.windowless .call-controls :global(.call-control) {
		border-radius: 999px;
	}
	button:focus-visible {
		outline: 2px solid currentColor;
		outline-offset: 1px;
	}
	.call-control:disabled,
	.text-action:disabled {
		opacity: 0.45;
		cursor: default;
	}
	@keyframes pulse {
		50% {
			opacity: 0.3;
		}
	}
	@media (prefers-reduced-motion: reduce) {
		.connecting-dot {
			animation: none;
		}
		.call-control,
		.avatar-content {
			transition: none;
		}
	}
</style>
