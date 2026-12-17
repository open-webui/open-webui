<script lang="ts">
	import { getAccessToken } from '$lib/stores/session';
	import { createEventDispatcher, getContext, onMount } from 'svelte';
	import { config, voiceCall } from '$lib/stores';
	import type { RealtimeCall } from '$lib/utils/realtime';
	import CallOverlay from './CallOverlay.svelte';
	import BridgeCallOverlay from './CallOverlay/BridgeCallOverlay.svelte';
	import { toast } from 'svelte-sonner';

	const i18n = getContext<any>('i18n');
	export let bridge: RealtimeCall;
	export let callMode = 'current';
	export let files: any[];
	export let submitPrompt: Function;
	export let stopResponse: Function;
	export let modelId: string;
	export let chatId: string;
	export let chatStreaming = false;
	export let eventTarget: EventTarget;
	let started = false;
	const dispatch = createEventDispatcher();

	const close = () => {
		voiceCall.set(false);
		dispatch('close');
	};

	onMount(() => {
		callMode =
			bridge?.connected || bridge?.connecting || $config?.audio?.realtime?.enabled
				? 'bridge'
				: 'current';
		if (callMode === 'bridge') {
			void bridge.connect(getAccessToken());
		} else if ($config?.audio?.stt?.engine === 'web') {
			toast.error($i18n.t('Call feature is not supported when using Web STT engine'));
			close();
			return;
		}
		started = true;
	});

	$: if (
		started &&
		callMode === 'bridge' &&
		!bridge?.connected &&
		!bridge?.connecting &&
		!bridge?.error
	)
		close();
</script>

{#if started}
	{#if callMode === 'bridge'}
		<BridgeCallOverlay {bridge} {modelId} on:close />
	{:else}
		<CallOverlay
			bind:files
			{submitPrompt}
			{stopResponse}
			{modelId}
			{chatId}
			{chatStreaming}
			{eventTarget}
			on:close
		/>
	{/if}
{/if}
