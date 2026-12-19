<script lang="ts">
	import type i18nType from '$lib/i18n';
	import { getContext, onDestroy, tick } from 'svelte';

	import { config } from '$lib/stores';
	import { getFileContentById } from '$lib/apis/files';
	import { injectCsp } from '$lib/utils/csp';
	import FilePreview from '$lib/components/chat/FileNav/FilePreview.svelte';
	import Icon from '$lib/components/chat/FileNav/Icon.svelte';
	import { fileIconName } from '$lib/components/chat/FileNav/fileIcon';
	import Spinner from '$lib/components/common/Spinner.svelte';
	import type ModelPreview from '$lib/components/common/ModelPreview.svelte';
	import { isHtmlFile, loadFilePreview, type LoadedPreview } from './filePreview';
	import { modelSlots } from './modelSlots';

	/** The node this is in. */
	export let id: string;
	export let file: string;
	export let name: string;
	/** Someone is using the preview, so it shows its controls. */
	export let using = false;

	const i18n: typeof i18nType = getContext('i18n');

	let preview: LoadedPreview | null = null;
	let loading = true;
	let loaded: Promise<void> = Promise.resolve();

	// A 3D model runs, or shows the last picture of itself.
	let running = false;
	let viewer: ModelPreview | undefined;
	let still = '';
	let whenReady: (() => void)[] = [];

	const clear = () => {
		for (const url of [preview?.fileImageUrl, preview?.fileVideoUrl, preview?.fileAudioUrl])
			if (url) URL.revokeObjectURL(url);
	};

	const show = (live: boolean) => {
		if (!live) still = viewer?.picture() || still;
		running = live;
	};

	const load = async (file: string, name: string) => {
		const data = await getFileContentById(file).catch(() => null);
		const next = data && (await loadFilePreview(data, name).catch(() => null));
		if (file !== current) return;
		clear();
		preview = next;
		loading = false;
		if (next?.fileModelData) modelSlots.request(id, show, using);
		else modelSlots.release(id);
	};
	let current = '';
	const open = (next: string) => {
		current = next;
		loaded = load(next, name);
	};
	$: open(file);
	$: if (preview?.fileModelData) modelSlots.request(id, show, using);

	const onReady = (drawn: boolean) => {
		if (drawn) modelSlots.ready(id);
		// One that can't be drawn says so, and needs no room.
		else modelSlots.release(id);
		for (const resolve of whenReady.splice(0)) resolve();
	};

	/** A picture of what nothing outside can copy, a running 3D model; everything else is in the page already. */
	export const draw = async (): Promise<string | null> => {
		await loaded;
		await tick();
		if (!preview?.fileModelData || (!running && still)) return null;
		if (!viewer?.picture())
			await Promise.race([
				new Promise<void>((resolve) => whenReady.push(resolve)),
				new Promise((resolve) => setTimeout(resolve, 5000))
			]);
		return viewer?.picture() || null;
	};

	onDestroy(() => {
		modelSlots.release(id);
		clear();
		current = '';
	});
</script>

{#if loading}
	<div class="flex size-full items-center justify-center"><Spinner className="size-4" /></div>
{:else if preview?.fileModelData}
	{#if running}
		{#key preview.fileModelData}
			{#await import('$lib/components/common/ModelPreview.svelte') then { default: ModelPreview }}
				<ModelPreview
					bind:this={viewer}
					data={preview.fileModelData}
					path={name}
					controls={using}
					{onReady}
				/>
			{/await}
		{/key}
	{:else if still}
		<img src={still} alt={name} draggable="false" class="size-full object-contain" />
	{:else}
		<div class="flex size-full items-center justify-center"><Spinner className="size-4" /></div>
	{/if}
{:else if preview?.fileContent !== undefined && isHtmlFile(name)}
	<!-- Someone else's file on a shared canvas: never with this site's origin, whatever the chat setting says. -->
	<iframe
		srcdoc={injectCsp(preview.fileContent, $config?.ui?.iframe_csp ?? '')}
		sandbox="allow-scripts"
		referrerpolicy="no-referrer"
		title={name}
		class="size-full border-0 bg-base-0"
	></iframe>
{:else if preview}
	<FilePreview selectedFile={name} {...preview} readOnly />
{:else}
	<div
		class="flex size-full flex-col items-center justify-center gap-1.5 p-3 text-center text-xs text-base-500"
	>
		<Icon name={fileIconName(name, 'file')} class="size-6" />
		<div class="max-w-full truncate">{name}</div>
		<div class="text-base-400">{$i18n.t('No preview available')}</div>
	</div>
{/if}
