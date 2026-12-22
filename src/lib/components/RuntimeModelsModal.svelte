<script lang="ts">
	import { getAccessToken } from '$lib/stores/session';
	import { getContext, onDestroy } from 'svelte';
	import { toast } from 'svelte-sonner';
	import Modal from '$lib/components/common/Modal.svelte';
	import Spinner from '$lib/components/common/Spinner.svelte';
	import ConfirmDialog from '$lib/components/common/ConfirmDialog.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import ModelMetadata, {
		fromGguf,
		type Entry,
		type Metadata
	} from '$lib/components/common/ModelMetadata.svelte';
	import ArrowDownTray from '$lib/components/icons/ArrowDownTray.svelte';
	import ArrowUpRight from '$lib/components/icons/ArrowUpRight.svelte';
	import Check from '$lib/components/icons/Check.svelte';
	import GarbageBin from '$lib/components/icons/GarbageBin.svelte';
	import Heart from '$lib/components/icons/Heart.svelte';
	import Photo from '$lib/components/icons/Photo.svelte';
	import Search from '$lib/components/icons/Search.svelte';
	import XMark from '$lib/components/icons/XMark.svelte';
	import {
		cancelRuntimePull,
		deleteRuntimeModel,
		getHuggingFaceVariants,
		getRuntimeModelInfo,
		getRuntimeModels,
		pullRuntimeModel,
		searchHuggingFace,
		type HuggingFaceVariant,
		type Runtime
	} from '$lib/apis/runtimes';
	import { mobile, socket } from '$lib/stores';
	import { formatFileSize } from '$lib/utils';

	const i18n = getContext<any>('i18n');

	export let show = false;
	export let runtime: Runtime | null = null;
	export let onChange: () => void = () => {};

	let models: { name: string; size: number }[] = [];
	let query = '';
	type Repo = { repo: string; downloads: number; likes: number };
	let repos: Repo[] = [];
	let searching = false;
	let searchId = 0;
	let debounce: ReturnType<typeof setTimeout>;
	let repo = '';
	let picked: Repo | null = null;
	let variants: HuggingFaceVariant[] = [];
	let pulling = '';
	let progress: { bytes: number; total: number } | null = null;
	let loading = false;
	let error = '';
	let toDelete = '';
	let showDelete = false;
	let chosen = '';
	let details: (Metadata & { summary: string }) | null = null;

	const downloads = new Intl.NumberFormat(undefined, { notation: 'compact' });
	$: names = new Set(models.map((model) => model.name));
	$: downloaded = (variant: HuggingFaceVariant) =>
		names.has(variant.stem) || names.has(`${variant.stem}.gguf`);

	const fileName = (variant: HuggingFaceVariant) =>
		`${variant.files[0].slice(0, variant.files[0].lastIndexOf('/') + 1)}${variant.stem}.gguf`;

	const avatar = (name: string) =>
		`https://huggingface.co/api/organizations/${name.split('/')[0]}/avatar?redirect=true`;
	const avatarFallback = (event: Event) => {
		const img = event.currentTarget as HTMLImageElement;
		if (img.src.includes('/organizations/'))
			img.src = img.src.replace('/organizations/', '/users/');
		else img.style.visibility = 'hidden';
	};

	let initialized = false;
	$: if (show && runtime && !initialized) {
		query = '';
		repo = '';
		picked = null;
		chosen = '';
		variants = [];
		error = '';
		models = [];
		loadModels();
		search('');
		$socket?.on('events', onPull);
		initialized = true;
	}
	$: if (!show && initialized) {
		initialized = false;
		clearTimeout(debounce);
		$socket?.off('events', onPull);
	}
	onDestroy(() => {
		clearTimeout(debounce);
		$socket?.off('events', onPull);
	});

	const loadModels = async () => {
		if (!runtime) return;
		models = await getRuntimeModels(getAccessToken(), runtime.id).catch((e) => {
			error = `${e}`;
			return [];
		});
	};

	const search = async (text: string) => {
		const id = ++searchId;
		searching = true;
		const found = await searchHuggingFace(getAccessToken(), text).catch((e) => {
			if (id === searchId) error = e instanceof Error ? e.message : String(e);
			return [];
		});
		if (id !== searchId) return;
		repos = found;
		searching = false;
	};

	const open = async (found: Repo) => {
		chosen = '';
		repo = found.repo;
		picked = found;
		variants = [];
		loading = true;
		error = '';
		variants = await getHuggingFaceVariants(getAccessToken(), found.repo).catch((e) => {
			error = e instanceof Error ? e.message : String(e);
			return [];
		});
		loading = false;
	};

	const choose = async (name: string) => {
		if (!runtime) return;
		chosen = name;
		repo = '';
		picked = null;
		variants = [];
		details = null;
		error = '';
		try {
			const found = await getRuntimeModelInfo(getAccessToken(), runtime.id, name);
			const general = found[0]?.metadata ?? {};
			if (chosen === name)
				details = {
					...fromGguf(found),
					summary: [general['general.architecture'], general['general.size_label']]
						.filter(Boolean)
						.join(' · ')
				};
		} catch (e) {
			if (chosen === name) error = e instanceof Error ? e.message : String(e);
		}
	};

	const onPull = (event: any) => {
		const data = event?.data;
		if (data?.type !== 'runtimes:pull' || data.id !== runtime?.id) return;
		if (data.step === 'progress') {
			progress = { bytes: data.bytes, total: data.total };
			pulling = data.stem ?? pulling;
			return;
		}
		pulling = '';
		progress = null;
		if (data.step === 'error') {
			error = data.message;
		} else {
			toast.success($i18n.t('Model downloaded'));
			loadModels();
		}
	};

	async function pull(variant: HuggingFaceVariant) {
		if (!runtime || pulling) return;
		pulling = variant.stem;
		progress = { bytes: 0, total: variant.size };
		error = '';
		try {
			await pullRuntimeModel(getAccessToken(), runtime.id, repo, variant.stem);
		} catch (e) {
			pulling = '';
			progress = null;
			error = e instanceof Error ? e.message : String(e);
		}
	}

	async function stop() {
		if (runtime) await cancelRuntimePull(getAccessToken(), runtime.id).catch(() => {});
	}

	async function remove(name: string) {
		if (!runtime) return;
		try {
			await deleteRuntimeModel(getAccessToken(), runtime.id, name);
			if (chosen === name) chosen = '';
			await loadModels();
			onChange();
		} catch (e) {
			error = e instanceof Error ? e.message : String(e);
		}
	}

	$: chosenSize = models.find((model) => model.name === chosen)?.size;
	$: detailSections = details
		? [
				{
					title: '',
					entries: [
						...(chosenSize === undefined
							? []
							: ([[$i18n.t('Size'), formatFileSize(chosenSize)]] as Entry[])),
						...(details.sections[0]?.entries ?? [])
					]
				},
				...details.sections.slice(1)
			]
		: [];

	let searchInput: HTMLInputElement;
	const label = 'px-2 pb-1 pt-2 text-xs text-base-500 dark:text-base-400';
	const row =
		'flex h-7 w-full shrink-0 items-center gap-2 rounded-lg px-2 text-xs transition-colors duration-75';
	const tile =
		'relative flex shrink-0 items-center justify-center overflow-hidden bg-base-1000/[0.06] font-medium uppercase text-base-500 dark:bg-base-0/[0.08] dark:text-base-400';
	const activeClass = (active: boolean) =>
		active
			? 'text-base-900 dark:text-base-0 bg-base-1000/[0.035] dark:bg-base-0/[0.045]'
			: 'text-base-700 hover:text-base-900 dark:text-base-300 dark:hover:text-base-100';
</script>

<Modal
	ariaLabel={$i18n.t('Models')}
	size="xl"
	bind:show
	className="bg-base-0 dark:bg-base-900 rounded-3xl overflow-hidden"
>
	<div class="flex h-[70dvh] min-h-0 flex-col md:flex-row dark:text-base-200">
		<div
			class="flex h-2/5 min-h-0 shrink-0 flex-col border-b border-base-50 dark:border-base-850/30 md:h-auto md:w-1/3 md:border-b-0 md:border-e md:bg-base-50 md:dark:bg-base-950"
		>
			<div class="flex min-w-0 items-baseline gap-1.5 px-4 pb-2 pt-3 dark:text-base-100">
				<h1 class="shrink-0 text-sm font-medium">{$i18n.t('Models')}</h1>
				<span class="truncate text-xs text-base-500">{runtime?.name ?? ''}</span>
			</div>

			<div class="flex min-w-0 items-center gap-1.5 px-4 pb-2">
				<Search className="size-3.5 shrink-0 text-base-400 dark:text-base-600" />
				<!-- svelte-ignore a11y-autofocus -->
				<input
					bind:this={searchInput}
					class="min-w-0 flex-1 bg-transparent py-0.5 text-xs text-base-700 outline-hidden placeholder:text-base-300 dark:text-base-300 dark:placeholder:text-base-700"
					bind:value={query}
					placeholder={$i18n.t('Search Hugging Face')}
					aria-label={$i18n.t('Search Hugging Face')}
					autocomplete="off"
					spellcheck="false"
					autofocus={!$mobile}
					on:input={() => {
						clearTimeout(debounce);
						debounce = setTimeout(() => search(query.trim()), 300);
					}}
				/>
				{#if searching}
					<Spinner className="size-3 shrink-0" />
				{:else if query}
					<button
						class="shrink-0 rounded-lg p-0.5 text-base-400 transition-colors hover:text-base-700 dark:text-base-600 dark:hover:text-base-300"
						type="button"
						aria-label={$i18n.t('Clear search')}
						on:click={() => {
							query = '';
							search('');
							searchInput?.focus();
						}}
					>
						<XMark className="size-3" strokeWidth="2" />
					</button>
				{/if}
			</div>

			<div class="min-h-0 flex-1 overflow-y-auto px-2 pb-2 scrollbar-hover">
				{#if !query.trim() && (models.length || progress)}
					<div class={label}>{$i18n.t('On this computer')}</div>
					{#if progress}
						<div class="{row} text-base-700 dark:text-base-300">
							<span class="min-w-0 flex-1 truncate" title={pulling}
								>{pulling || $i18n.t('Downloading')}</span
							>
							<span class="shrink-0 tabular-nums text-[0.6875rem] text-base-500 dark:text-base-400">
								{$i18n.t('{{done}} of {{total}}', {
									done: formatFileSize(progress.bytes),
									total: formatFileSize(progress.total)
								})}
							</span>
							<svg
								class="size-3.5 shrink-0 -rotate-90"
								viewBox="0 0 24 24"
								fill="none"
								stroke-width="3"
								role="progressbar"
								aria-label={pulling || $i18n.t('Downloading')}
								aria-valuemin={0}
								aria-valuemax={100}
								aria-valuenow={Math.round((100 * progress.bytes) / Math.max(1, progress.total))}
							>
								<circle cx="12" cy="12" r="9" class="stroke-base-200 dark:stroke-base-700" />
								<circle
									cx="12"
									cy="12"
									r="9"
									pathLength="100"
									stroke-dasharray={`${(100 * progress.bytes) / Math.max(1, progress.total)} 100`}
									stroke-linecap="round"
									class="stroke-base-500 transition-all dark:stroke-base-400"
								/>
							</svg>
							<button
								class="shrink-0 text-base-500 hover:text-base-900 dark:hover:text-base-100"
								type="button"
								on:click={stop}>{$i18n.t('Stop')}</button
							>
						</div>
					{/if}
					{#each models as model (model.name)}
						<div class="group {row} {activeClass(chosen === model.name)}">
							<button
								aria-current={chosen === model.name ? 'true' : undefined}
								class="flex min-w-0 flex-1 items-center gap-2 text-start"
								type="button"
								title={model.name}
								on:click={() => choose(model.name)}
							>
								<span class="min-w-0 flex-1 truncate">{model.name}</span>
								<span class="shrink-0 text-[0.6875rem] text-base-500 dark:text-base-400"
									>{formatFileSize(model.size)}</span
								>
							</button>
							<Tooltip content={$i18n.t('Delete')}>
								<button
									class="flex shrink-0 text-base-400 opacity-0 transition hover:text-base-900 focus-visible:opacity-100 group-hover:opacity-100 dark:hover:text-base-100"
									type="button"
									aria-label={`${$i18n.t('Delete')}: ${model.name}`}
									on:click={() => {
										toDelete = model.name;
										showDelete = true;
									}}
								>
									<GarbageBin className="size-3.5" />
								</button>
							</Tooltip>
						</div>
					{/each}
				{/if}

				<div class={label}>
					{query.trim() ? $i18n.t('Hugging Face') : $i18n.t('Popular on Hugging Face')}
				</div>
				{#each repos as found (found.repo)}
					<button
						aria-current={repo === found.repo ? 'true' : undefined}
						class="{row} text-start {activeClass(repo === found.repo)}"
						type="button"
						title={found.repo}
						on:click={() => open(found)}
					>
						<span class="{tile} size-4 rounded text-[0.5625rem]">
							{found.repo[0]}
							<img
								class="absolute inset-0 size-full object-cover"
								src={avatar(found.repo)}
								alt=""
								loading="lazy"
								on:error={avatarFallback}
							/>
						</span>
						<span class="min-w-0 flex-1 truncate"
							><span class="text-base-500">{found.repo.split('/')[0]}/</span>{found.repo.split(
								'/'
							)[1]}</span
						>
						<span
							class="flex shrink-0 items-center gap-0.5 tabular-nums text-[0.6875rem] text-base-500 dark:text-base-400"
							title={$i18n.t('{{count}} downloads', { count: downloads.format(found.downloads) })}
						>
							<ArrowDownTray className="size-3" />
							{downloads.format(found.downloads)}
						</span>
					</button>
				{:else}
					{#if !searching}
						<div class="px-2 py-1.5 text-xs text-base-500 dark:text-base-400">
							{$i18n.t('No results found')}
						</div>
					{/if}
				{/each}
			</div>
		</div>

		<div class="flex min-h-0 min-w-0 flex-1 flex-col">
			<div class="flex items-start justify-between gap-2 px-5 pb-2 pt-3 dark:text-base-100">
				{#if picked}
					<div class="flex min-w-0 items-center gap-2.5">
						<span class="{tile} size-9 rounded-xl text-sm">
							{picked.repo[0]}
							<img
								class="absolute inset-0 size-full object-cover"
								src={avatar(picked.repo)}
								alt=""
								on:error={avatarFallback}
							/>
						</span>
						<div class="min-w-0">
							<a
								class="group flex min-w-0 items-center gap-1 text-sm font-medium"
								href={`https://huggingface.co/${picked.repo}`}
								target="_blank"
								rel="noopener noreferrer"
								title={picked.repo}
							>
								<span class="truncate">{picked.repo}</span>
								<ArrowUpRight
									className="size-3 shrink-0 text-base-400 transition group-hover:text-base-700 dark:group-hover:text-base-200"
								/>
							</a>
							<div class="flex items-center gap-2.5 tabular-nums text-xs text-base-500">
								<span
									class="flex items-center gap-0.5"
									title={$i18n.t('{{count}} downloads', {
										count: downloads.format(picked.downloads)
									})}
								>
									<ArrowDownTray className="size-3" />{downloads.format(picked.downloads)}
								</span>
								<span class="flex items-center gap-0.5" title={$i18n.t('Likes')}>
									<Heart className="size-3" />{downloads.format(picked.likes)}
								</span>
								{#if !loading}
									<span>{$i18n.t('{{count}} quants', { count: variants.length })}</span>
								{/if}
							</div>
						</div>
					</div>
				{:else if chosen}
					<div class="min-w-0">
						<h2 class="truncate text-sm font-medium" title={chosen}>{chosen}</h2>
						<div class="truncate text-xs text-base-500">{details?.summary ?? ''}</div>
					</div>
				{:else}
					<div></div>
				{/if}
				<div class="flex shrink-0 items-center gap-1">
					{#if chosen}
						<Tooltip content={$i18n.t('Delete')}>
							<button
								class="flex rounded-lg p-1 text-base-500 transition hover:text-base-700 disabled:opacity-50 dark:text-base-400 dark:hover:text-base-200"
								type="button"
								aria-label={$i18n.t('Delete')}
								on:click={() => {
									toDelete = chosen;
									showDelete = true;
								}}
							>
								<GarbageBin className="size-3.5" />
							</button>
						</Tooltip>
					{/if}
					<button
						class="rounded-lg py-1 text-base-500 transition hover:text-base-700 dark:text-base-400 dark:hover:text-base-200"
						aria-label={$i18n.t('Close')}
						type="button"
						on:click={() => (show = false)}
					>
						<XMark className="size-4" />
					</button>
				</div>
			</div>

			<div class="min-h-0 flex-1 overflow-y-auto px-3 pb-3 scrollbar-hover dark:text-base-200">
				{#if error}
					<div
						class="whitespace-pre-wrap break-words px-2 py-1.5 text-xs text-base-700 dark:text-base-300"
						role="alert"
					>
						{error}
					</div>
				{/if}

				{#if chosen}
					<div class="px-2">
						{#if details}
							<ModelMetadata tags={details.tags} sections={detailSections} texts={details.texts} />
						{:else if !error}
							<div class="flex min-h-20 items-center justify-center">
								<Spinner className="size-5" />
							</div>
						{/if}
					</div>
				{:else if !repo}
					{#if !error}
						<div
							class="flex h-full items-center justify-center text-xs text-base-500 dark:text-base-400"
						>
							{$i18n.t('Select a repository')}
						</div>
					{/if}
				{:else if loading}
					<div class="flex min-h-20 items-center justify-center">
						<Spinner className="size-5" />
					</div>
				{:else}
					{#each variants as variant (variant.stem)}
						{@const have = downloaded(variant)}
						{@const downloading = pulling === variant.stem && progress}
						<div
							class="group/quant flex w-full items-center gap-2 rounded-lg px-2 py-1 text-xs {pulling &&
							pulling !== variant.stem
								? 'opacity-50'
								: ''}"
						>
							<button
								class="flex min-w-0 flex-1 items-center gap-3 text-start text-base-700 hover:text-base-900 disabled:cursor-default dark:text-base-300 dark:hover:text-base-100"
								type="button"
								disabled={pulling !== '' || have}
								title={have ? $i18n.t('Downloaded') : $i18n.t('Download')}
								on:click={() => pull(variant)}
							>
								<span class="flex min-w-0 flex-1 flex-col">
									<span class="flex min-w-0 items-center gap-1.5">
										<span class="truncate">{variant.name}</span>
										{#if variant.vision}
											<Tooltip content={$i18n.t('Vision')}>
												<Photo className="size-3 shrink-0 text-base-500" />
											</Tooltip>
										{/if}
									</span>
									<span
										class="truncate text-[0.6875rem] text-base-500 dark:text-base-400"
										title={variant.files.join('\n')}>{fileName(variant)}</span
									>
								</span>
								<span
									class="min-w-16 shrink-0 text-end tabular-nums text-[0.6875rem] text-base-500 dark:text-base-400"
								>
									{#if downloading && progress}
										{$i18n.t('{{done}} of {{total}}', {
											done: formatFileSize(progress.bytes),
											total: formatFileSize(progress.total)
										})}
									{:else}
										{formatFileSize(variant.size)}
									{/if}
								</span>
								<span class="flex w-3.5 shrink-0 justify-center text-base-500">
									{#if downloading && progress}
										<svg
											class="size-3.5 -rotate-90"
											viewBox="0 0 24 24"
											fill="none"
											stroke-width="3"
											role="progressbar"
											aria-label={variant.name}
											aria-valuemin={0}
											aria-valuemax={100}
											aria-valuenow={Math.round(
												(100 * progress.bytes) / Math.max(1, progress.total)
											)}
										>
											<circle cx="12" cy="12" r="9" class="stroke-base-200 dark:stroke-base-700" />
											<circle
												cx="12"
												cy="12"
												r="9"
												pathLength="100"
												stroke-dasharray={`${(100 * progress.bytes) / Math.max(1, progress.total)} 100`}
												stroke-linecap="round"
												class="stroke-base-500 transition-all dark:stroke-base-400"
											/>
										</svg>
									{:else if pulling === variant.stem}
										<Spinner className="size-3.5" />
									{:else if have}
										<Check className="size-3.5" strokeWidth="2" />
									{:else}
										<ArrowDownTray
											className="size-3.5 opacity-0 transition group-hover/quant:opacity-100"
										/>
									{/if}
								</span>
							</button>
							{#if pulling === variant.stem}
								<button
									class="shrink-0 text-base-500 hover:text-base-900 dark:hover:text-base-100"
									type="button"
									on:click={stop}>{$i18n.t('Stop')}</button
								>
							{/if}
						</div>
					{:else}
						{#if !error}
							<div class="px-2 py-1.5 text-xs text-base-500 dark:text-base-400">
								{$i18n.t('No GGUF files in this repository.')}
							</div>
						{/if}
					{/each}
				{/if}
			</div>
		</div>
	</div>
</Modal>

<ConfirmDialog
	bind:show={showDelete}
	message={$i18n.t('Delete {{name}} from this computer?', { name: toDelete })}
	confirmLabel={$i18n.t('Delete')}
	on:confirm={() => remove(toDelete)}
/>
