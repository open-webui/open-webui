<script lang="ts">
	import type i18nType from '$lib/i18n';
	import { getContext, onDestroy, tick } from 'svelte';
	import { toast } from 'svelte-sonner';

	import { config } from '$lib/stores';
	import { getFileContentById } from '$lib/apis/files';
	import { injectCsp } from '$lib/utils/csp';
	import type { ExcelWorkbookEditor } from '$lib/utils/excelToTable';
	import FileCodeEditor from '$lib/components/chat/FileNav/FileCodeEditor.svelte';
	import FilePreview from '$lib/components/chat/FileNav/FilePreview.svelte';
	import MarkdownFileEditor from '$lib/components/chat/FileNav/MarkdownFileEditor.svelte';
	import Icon from '$lib/components/chat/FileNav/Icon.svelte';
	import { fileIconName } from '$lib/components/chat/FileNav/fileIcon';
	import ExcelPreview from '$lib/components/common/ExcelPreview.svelte';
	import Spinner from '$lib/components/common/Spinner.svelte';
	import type ModelPreview from '$lib/components/common/ModelPreview.svelte';
	import type { CanvasContext } from './elements';
	import {
		extensionOf,
		isDrawnText,
		isHtmlFile,
		isMarkdownFile,
		loadFilePreview,
		textFormat,
		type LoadedPreview
	} from './filePreview';
	import { modelSlots } from './modelSlots';

	/** The node this is in. */
	export let id: string;
	export let file: string;
	export let name: string;
	/** Someone is using the preview, so it shows its controls. */
	export let using = false;
	/** A file shown as a page or a table is shown as its text, to edit it. */
	export let source = false;
	export let editableInPlace = false;

	const i18n: typeof i18nType = getContext('i18n');
	const canvas = getContext<CanvasContext>('canvas');

	let preview: LoadedPreview | null = null;
	let loading = true;
	$: editableInPlace =
		extensionOf(name) === 'xlsx'
			? !!preview?.excelWorkbook
			: preview?.fileContent !== undefined && !isDrawnText(name) && !isMarkdownFile(name);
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

	// Editing starts with the first use, and what was typed is kept after a pause, and when leaving.
	let used = false;
	$: if (using && canvas.canEdit) used = true;
	// Saving uploads the whole file to the canvas, so one that was only pointed to is just shown.
	let isCanvasFile = false;
	$: editable = used && isCanvasFile;

	let original = new ArrayBuffer(0);
	let text = '';
	let savedText = '';
	let workbook: ExcelWorkbookEditor | null = null;
	let sheets: ExcelPreview | undefined;
	let saving = false;
	let timer: ReturnType<typeof setTimeout>;

	const isChanged = () =>
		preview?.fileContent !== undefined ? text !== savedText : !!workbook?.dirty;

	const save = async () => {
		clearTimeout(timer);
		if (saving || !editable || !isChanged()) return;
		saving = true;
		const written = text;
		try {
			const data = workbook
				? await workbook.bytes()
				: new TextEncoder().encode(textFormat(original)(written)).buffer;
			const before = original;
			await canvas.saveFile(id, new File([data], name), before, (saved) => (current = saved));
			original = data;
			workbook?.markSaved(data);
			savedText = written;
		} catch (error) {
			toast.error(`${error}`);
			return;
		} finally {
			saving = false;
		}
		// Typed in the meantime.
		if (isChanged()) saveSoon();
	};
	const saveSoon = () => {
		clearTimeout(timer);
		timer = setTimeout(() => {
			// A cell that is being typed in is not finished.
			if (sheets?.captureEdit()) saveSoon();
			else save();
		}, 1500);
	};
	$: if (text !== savedText) saveSoon();
	$: if (!using) leave();
	const leave = () => {
		sheets?.flushEdit();
		save();
	};

	const openWorkbook = async () => {
		if (extensionOf(name) !== 'xlsx' || !preview?.excelWorkbook || workbook) return;
		const { ExcelWorkbookEditor } = await import('$lib/utils/excelToTable');
		// One that can't be changed safely, such as a signed one, can still be read.
		workbook = await ExcelWorkbookEditor.open(preview.excelWorkbook, original).catch(() => null);
	};
	$: if (editable && preview?.excelWorkbook) openWorkbook();

	const load = async (file: string, name: string) => {
		const [data, isUploadedHere] = await Promise.all([
			getFileContentById(file).catch(() => null),
			canvas.canEdit && canvas.isCanvasFile(file)
		]);
		const next = data && (await loadFilePreview(data, name).catch(() => null));
		if (file !== current) return;
		clear();
		isCanvasFile = isUploadedHere;
		original = data ?? new ArrayBuffer(0);
		workbook = null;
		text = savedText = (next?.fileContent ?? '').replace(/\r\n/g, '\n');
		preview = next;
		loading = false;
		if (next?.fileModelData) modelSlots.request(id, show, using);
		else modelSlots.release(id);
	};
	let current = '';
	const open = (next: string) => {
		// Saved from here, or about to be: what is being typed stays, and the last one to save wins.
		if (next === current || saving || (current && isChanged())) return;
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
		leave();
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
{:else if preview?.fileContent !== undefined && (source || !(isDrawnText(name) || isMarkdownFile(name)))}
	<FileCodeEditor
		bind:value={text}
		filePath={name}
		ariaLabel={$i18n.t('File content')}
		readOnly={!editable}
		onSave={save}
	/>
{:else if preview?.fileContent !== undefined && editable && isMarkdownFile(name)}
	<MarkdownFileEditor bind:value={text} path={name} onSave={save} />
{:else if preview?.excelWorkbook}
	<ExcelPreview
		bind:this={sheets}
		workbook={preview.excelWorkbook}
		bind:selectedSheet={preview.selectedExcelSheet}
		editor={workbook}
		{saving}
		onDirtyChange={(changed) => changed && saveSoon()}
		onSave={save}
	/>
{:else if preview?.fileContent !== undefined && isHtmlFile(name)}
	<!-- Someone else's file on a shared canvas: never with this site's origin, whatever the chat setting says. -->
	<iframe
		srcdoc={injectCsp(text, $config?.ui?.iframe_csp ?? '')}
		sandbox="allow-scripts"
		referrerpolicy="no-referrer"
		title={name}
		class="size-full border-0 bg-base-0"
	></iframe>
{:else if preview}
	<FilePreview
		selectedFile={name}
		{...preview}
		fileContent={preview.fileContent === undefined ? null : text}
		readOnly
	/>
{:else}
	<div
		class="flex size-full flex-col items-center justify-center gap-1.5 p-3 text-center text-xs text-base-500"
	>
		<Icon name={fileIconName(name, 'file')} class="size-6" />
		<div class="max-w-full truncate">{name}</div>
		<div class="text-base-400">{$i18n.t('No preview available')}</div>
	</div>
{/if}
