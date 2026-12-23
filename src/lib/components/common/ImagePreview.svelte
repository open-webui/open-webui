<script lang="ts">
	import { getAccessToken } from '$lib/stores/session';
	import { onDestroy, getContext } from 'svelte';
	import { get } from 'svelte/store';

	import { toast } from 'svelte-sonner';
	import fileSaver from 'file-saver';
	const { saveAs } = fileSaver;
	import { v4 as uuidv4 } from 'uuid';

	import { WEBUI_BASE_URL } from '$lib/constants';
	import { mobile, settings, imageModels, temporaryChat, user } from '$lib/stores';
	import { getImageModels } from '$lib/apis/images';
	import { uploadFile } from '$lib/apis/files';
	import { matchKeybinding, Shortcut } from '$lib/shortcuts';
	import PanzoomContainer from '$lib/components/common/PanzoomContainer.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import Spinner from '$lib/components/common/Spinner.svelte';
	import ImageMaskEditor from '$lib/components/common/ImageMaskEditor.svelte';
	import ImageMarkupEditor from '$lib/components/common/ImageMarkupEditor.svelte';
	import * as FocusTrap from 'focus-trap';
	import XMark from '$lib/components/icons/XMark.svelte';
	import Download from '$lib/components/icons/Download.svelte';
	import EditPencil from '$lib/components/icons/EditPencil.svelte';
	import FrameSelect from '$lib/components/icons/FrameSelect.svelte';
	import CursorPointer from '$lib/components/icons/CursorPointer.svelte';
	import ArrowUpRight from '$lib/components/icons/ArrowUpRight.svelte';
	import Square from '$lib/components/icons/Square.svelte';
	import TextIcon from '$lib/components/icons/Text.svelte';
	import Eraser from '$lib/components/icons/Eraser.svelte';
	import ArrowUturnLeft from '$lib/components/icons/ArrowUturnLeft.svelte';
	import ArrowUturnRight from '$lib/components/icons/ArrowUturnRight.svelte';
	import Trash from '$lib/components/icons/Trash.svelte';
	import Check from '$lib/components/icons/Check.svelte';

	export let show = false;
	export let src = '';
	export let alt = '';
	/** The image's mask: when set, the viewer opens in Edit area with it loaded. */
	export let mask = '';
	/** Takes the edited image as a composer file item; without it there are no edit tools. */
	export let onEdit: ((file: object, upload: File) => void) | null = null;

	const i18n = getContext('i18n');

	// The bar of the file preview (FilePreview.svelte) and its toggle state (Embeds.svelte).
	const barClass =
		'flex items-center gap-0.5 rounded-lg border border-base-200/60 bg-base-0/90 px-1 py-0.5 shadow-lg backdrop-blur-sm dark:border-base-700/60 dark:bg-base-850/90 select-none';
	const buttonClass =
		'inline-flex h-7 min-w-7 shrink-0 items-center justify-center rounded-md p-1.5 transition disabled:opacity-30';
	const idleClass = 'text-base-500 hover:bg-base-100 dark:text-base-400 dark:hover:bg-base-800';
	const activeClass = 'bg-base-100 text-base-900 dark:bg-base-800 dark:text-base-0';
	// The Actions circle's shape (SearchModal.svelte) on the bar's surface, solid over the dimmed chat.
	const circleClass =
		'flex size-6.5 shrink-0 items-center justify-center rounded-full border border-base-200/60 bg-base-0 text-base-500 shadow-lg transition-colors hover:bg-base-100 hover:text-base-900 dark:border-base-700/60 dark:bg-base-850 dark:text-base-400 dark:hover:bg-base-800 dark:hover:text-base-0';

	let previewElement = null;
	let focusTrap: FocusTrap.FocusTrap | null = null;

	let panzoomRef: PanzoomContainer;
	let zoomLevel = 1;
	let imageElement: HTMLImageElement;
	let imageLoaded = false;

	let mode: '' | 'mask' | 'markup' = '';
	let panning = false;
	let saving = false;

	let maskEditor: ImageMaskEditor;
	let maskBase: ImageBitmap | null = null;
	let erase = false;
	let size = 40;
	let maskCanUndo = false;
	let maskDirty = false;

	let markupEditor: ImageMarkupEditor;
	let tool: 'select' | 'pen' | 'arrow' | 'rect' | 'text' | 'eraser' = 'pen';
	let color = '#ef4444';
	let markupCanUndo = false;
	let markupCanRedo = false;
	let markupDirty = false;

	$: if (show && onEdit && $imageModels === null) {
		getImageModels(getAccessToken())
			.then((models) => imageModels.set(models))
			.catch(() => imageModels.set([]));
	}
	$: canEdit =
		onEdit &&
		!$temporaryChat &&
		($user?.role === 'admin' || ($user?.permissions?.chat?.file_upload ?? true)) &&
		($imageModels ?? []).some((model) => model.image_edit);
	$: markupTools = [
		{ id: 'select', label: $i18n.t('Select'), icon: CursorPointer },
		{ id: 'pen', label: $i18n.t('Pen'), icon: EditPencil },
		{ id: 'arrow', label: $i18n.t('Arrow'), icon: ArrowUpRight },
		{ id: 'rect', label: $i18n.t('Rectangle'), icon: Square },
		{ id: 'text', label: $i18n.t('Text'), icon: TextIcon }
	] as const;
	$: if (!show) imageLoaded = false;
	// A masked image opens straight in Edit area, with its paint loaded to adjust.
	$: mode = show && mask ? 'mask' : '';
	$: if (show && mask) {
		fetchBlob(mask)
			.then((blob) => createImageBitmap(blob))
			.then((bitmap) => (maskBase = bitmap))
			.catch(() => (maskBase = null));
	}

	// Images and masks may sit on the backend's origin, which needs the token.
	const fetchBlob = async (url: string) => {
		const backendOrigin = new URL(WEBUI_BASE_URL || '/', window.location.origin).origin;
		const isBackendUrl = new URL(url, window.location.origin).origin === backendOrigin;
		const res = await fetch(
			url,
			isBackendUrl && getAccessToken()
				? { headers: { Authorization: `Bearer ${getAccessToken()}` } }
				: undefined
		);
		if (!res.ok) throw new Error(`${res.status}`);
		return res.blob();
	};

	const download = () => {
		if (src.startsWith('data:image/')) {
			const base64Data = src.split(',')[1];
			const mimeType = src.match(/^data:([^;,]+)/)[1];
			const blob = new Blob([Uint8Array.from(atob(base64Data), (c) => c.charCodeAt(0))], {
				type: mimeType
			});

			// create file name based on the MIME type, alt should be a valid file name with extension
			const fileName = `${$i18n
				.t('Generated Image')
				.toLowerCase()
				.replace(/ /g, '_')}.${mimeType.split('/')[1].split(/[+;]/)[0]}`;

			// Use FileSaver to save the blob
			saveAs(blob, fileName);
			return;
		} else if (src.startsWith('blob:')) {
			// Handle blob URLs
			fetch(src)
				.then((response) => response.blob())
				.then((blob) => {
					// detect the MIME type from the blob
					const mimeType = blob.type || 'image/png';

					// Create a new Blob with the correct MIME type
					const blobWithType = new Blob([blob], { type: mimeType });

					// create file name based on the MIME type, alt should be a valid file name with extension
					const fileName = `${$i18n
						.t('Generated Image')
						.toLowerCase()
						.replace(/ /g, '_')}.${mimeType.split('/')[1].split(/[+;]/)[0]}`;

					// Use FileSaver to save the blob
					saveAs(blobWithType, fileName);
				})
				.catch((error) => {
					console.error('Error downloading blob:', error);
				});
			return;
		} else if (src.startsWith('/') || src.startsWith('http://') || src.startsWith('https://')) {
			// Handle remote URLs
			const backendOrigin = new URL(WEBUI_BASE_URL || '/', window.location.origin).origin;
			const isBackendUrl = new URL(src, window.location.origin).origin === backendOrigin;

			fetch(
				src,
				isBackendUrl && getAccessToken()
					? { headers: { Authorization: `Bearer ${getAccessToken()}` } }
					: undefined
			)
				.then((response) => {
					if (!response.ok) {
						throw new Error(`Failed to download image: ${response.status}`);
					}
					return response.blob();
				})
				.then((blob) => {
					// detect the MIME type from the blob
					const mimeType = blob.type || 'image/png';

					// Create a new Blob with the correct MIME type
					const blobWithType = new Blob([blob], { type: mimeType });

					// create file name based on the MIME type, alt should be a valid file name with extension
					const fileName = `${$i18n
						.t('Generated Image')
						.toLowerCase()
						.replace(/ /g, '_')}.${mimeType.split('/')[1].split(/[+;]/)[0]}`;

					// Use FileSaver to save the blob
					saveAs(blobWithType, fileName);
				})
				.catch((error) => {
					console.error('Error downloading remote image:', error);
					toast.error($i18n.t('Failed to download image'));
				});
			return;
		}
	};

	// Edit area: the paint, then a copy of the image pointing at it (meta.data.mask).
	// Markup: a clean copy, then the marked image pointing at it (meta.data.original), so a
	// vision model sees the marks and an image edit can send the clean image beside them.
	const done = async () => {
		if (saving || !(mode === 'mask' ? maskDirty : markupDirty)) return;
		saving = true;
		try {
			const image = await fetchBlob(src);
			const extension = (image.type.split('/')[1] || 'png').split(/[+;]/)[0];
			const name = /\.\w+$/.test(alt) ? alt : `${alt || $i18n.t('Image')}.${extension}`;
			const clean = new File([image], name, { type: image.type || 'image/png' });
			const [first, second, key] =
				mode === 'mask'
					? [
							new File([await maskEditor.toBlob()], 'mask.png', { type: 'image/png' }),
							clean,
							'mask'
						]
					: [
							clean,
							new File([await markupEditor.toBlob(image)], name.replace(/\.\w+$/, '.png'), {
								type: 'image/png'
							}),
							'original'
						];

			const uploadedFirst = await uploadFile(getAccessToken(), first, null, false);
			const uploaded = await uploadFile(
				getAccessToken(),
				second,
				{ [key]: uploadedFirst.id },
				false
			);
			show = false;
			onEdit?.(
				{
					type: 'file',
					file: uploaded,
					id: uploaded.id,
					url: `${uploaded.id}`,
					name: second.name,
					collection_name: '',
					status: 'uploaded',
					size: second.size,
					content_type: uploaded.meta?.content_type,
					itemId: uuidv4()
				},
				second
			);
		} catch (e) {
			toast.error($i18n.t('Failed to edit image'));
			console.error(e);
		} finally {
			saving = false;
		}
	};

	const handleKeyDown = (event: KeyboardEvent) => {
		const target = event.target as Element;
		if (mode) {
			const typing = target?.closest?.('input, textarea, button');
			if (event.key === ' ' && !typing) {
				event.preventDefault();
				panning = true;
			} else if (event.key === 'Escape') {
				mode = '';
			} else if (event.key === 'Enter' && !typing) {
				done();
			}
			return;
		}
		if (
			event.key === 'Escape' ||
			($settings?.keyboardShortcuts !== false && matchKeybinding(event) === Shortcut.CLOSE_MODAL)
		) {
			show = false;
		}
	};

	const handleKeyUp = (event: KeyboardEvent) => {
		if (event.key === ' ') panning = false;
	};

	$: if (show && previewElement) {
		document.body.appendChild(previewElement);
		const isMobile = get(mobile);
		focusTrap = FocusTrap.createFocusTrap(previewElement, {
			escapeDeactivates: false,
			initialFocus: isMobile ? previewElement : undefined,
			setReturnFocus: (previous) =>
				isMobile && previous.matches('input, textarea, [contenteditable="true"]')
					? false
					: previous,
			allowOutsideClick: true
		});
		focusTrap.activate();
		window.addEventListener('keydown', handleKeyDown);
		window.addEventListener('keyup', handleKeyUp);
		document.body.style.overflow = 'hidden';
	} else if (previewElement) {
		focusTrap?.deactivate();
		focusTrap = null;
		window.removeEventListener('keydown', handleKeyDown);
		window.removeEventListener('keyup', handleKeyUp);
		document.body.removeChild(previewElement);
		document.body.style.overflow = 'unset';
	}

	onDestroy(() => {
		focusTrap?.deactivate();
		focusTrap = null;
		window.removeEventListener('keydown', handleKeyDown);
		window.removeEventListener('keyup', handleKeyUp);
		show = false;

		if (previewElement && previewElement.parentNode === document.body) {
			document.body.removeChild(previewElement);
		}
		// NOTE: If multiple modals can stack in the future, direct "unset" may
		// re-enable page scroll too early. Consider a shared body-scroll lock manager.
		document.body.style.overflow = 'unset';
	});
</script>

{#if show}
	<!-- svelte-ignore a11y-click-events-have-key-events -->
	<!-- svelte-ignore a11y-no-static-element-interactions -->
	<div
		bind:this={previewElement}
		role="dialog"
		aria-modal="true"
		aria-label={alt || $i18n.t('Image')}
		tabindex="-1"
		class="modal fixed top-0 end-0 start-0 bottom-0 bg-base-1000/45 dark:bg-base-1000/60 backdrop-blur-sm w-full h-screen max-h-[100dvh] flex justify-center z-9999 overflow-hidden overscroll-contain"
	>
		<!-- The bars sit inside panzoom's owner: keep their presses from panning. -->
		<div
			class="absolute top-3 end-3 z-20 flex items-center gap-1 select-none"
			on:mousedown|stopPropagation
			on:touchstart={(e) => {
				if (e.touches.length === 1) e.stopPropagation();
			}}
		>
			<Tooltip content={$i18n.t('Download')}>
				<button
					type="button"
					class={circleClass}
					aria-label={$i18n.t('Download')}
					on:click={download}
				>
					<Download className="size-3" />
				</button>
			</Tooltip>
			<Tooltip content={$i18n.t('Close')}>
				<button
					type="button"
					class={circleClass}
					aria-label={$i18n.t('Close')}
					on:click={() => {
						show = false;
					}}
				>
					<XMark className="size-3" />
				</button>
			</Tooltip>
		</div>

		<PanzoomContainer
			bind:this={panzoomRef}
			bind:zoomLevel
			className="flex h-full max-h-full w-full justify-center items-center z-0 px-4 py-16"
		>
			<div class="relative">
				<img
					bind:this={imageElement}
					{src}
					{alt}
					class="block max-h-[calc(100dvh-8rem)] max-w-[calc(100vw-2rem)] select-none"
					draggable="false"
					on:load={() => (imageLoaded = true)}
				/>
				{#if imageLoaded && mode === 'mask'}
					<ImageMaskEditor
						bind:this={maskEditor}
						image={imageElement}
						base={maskBase}
						{panning}
						bind:erase
						bind:size
						bind:canUndo={maskCanUndo}
						bind:dirty={maskDirty}
					/>
				{:else if imageLoaded && mode === 'markup'}
					<ImageMarkupEditor
						bind:this={markupEditor}
						image={imageElement}
						{panning}
						bind:tool
						bind:color
						bind:canUndo={markupCanUndo}
						bind:canRedo={markupCanRedo}
						bind:dirty={markupDirty}
					/>
				{/if}
			</div>
		</PanzoomContainer>

		<div
			class="absolute bottom-3 left-1/2 -translate-x-1/2 z-20 {barClass}"
			on:mousedown|stopPropagation
			on:touchstart={(e) => {
				if (e.touches.length === 1) e.stopPropagation();
			}}
		>
			<!-- Pinch covers in/out on coarse pointers; reset has no gesture, so it stays -->
			<button
				type="button"
				class="{buttonClass} {idleClass} {($settings?.highContrastMode ?? false)
					? ''
					: 'pointer-coarse:hidden'}"
				on:click={() => panzoomRef?.zoomOut()}
				aria-label={$i18n.t('Zoom out')}
			>
				<svg
					xmlns="http://www.w3.org/2000/svg"
					viewBox="0 0 20 20"
					fill="currentColor"
					class="size-3.5"
				>
					<path
						fill-rule="evenodd"
						d="M4 10a.75.75 0 0 1 .75-.75h10.5a.75.75 0 0 1 0 1.5H4.75A.75.75 0 0 1 4 10Z"
						clip-rule="evenodd"
					/>
				</svg>
			</button>
			<button
				type="button"
				class="h-7 min-w-12 shrink-0 rounded-md px-1.5 py-1 text-center text-[0.6875rem] font-normal tabular-nums transition {idleClass}"
				on:click={() => panzoomRef?.reset()}
				aria-label={`${$i18n.t('Reset zoom')}: ${Math.round(zoomLevel * 100)}%`}
			>
				{Math.round(zoomLevel * 100)}%
			</button>
			<button
				type="button"
				class="{buttonClass} {idleClass} {($settings?.highContrastMode ?? false)
					? ''
					: 'pointer-coarse:hidden'}"
				on:click={() => panzoomRef?.zoomIn()}
				aria-label={$i18n.t('Zoom in')}
			>
				<svg
					xmlns="http://www.w3.org/2000/svg"
					viewBox="0 0 20 20"
					fill="currentColor"
					class="size-3.5"
				>
					<path
						d="M10.75 4.75a.75.75 0 0 0-1.5 0v4.5h-4.5a.75.75 0 0 0 0 1.5h4.5v4.5a.75.75 0 0 0 1.5 0v-4.5h4.5a.75.75 0 0 0 0-1.5h-4.5v-4.5Z"
					/>
				</svg>
			</button>
			{#if mode === 'mask'}
				<Tooltip content={$i18n.t('Brush')}>
					<button
						type="button"
						class="{buttonClass} {erase ? idleClass : activeClass}"
						aria-label={$i18n.t('Brush')}
						aria-pressed={!erase}
						on:click={() => (erase = false)}
					>
						<EditPencil className="size-3.5" />
					</button>
				</Tooltip>
				<Tooltip content={$i18n.t('Eraser')}>
					<button
						type="button"
						class="{buttonClass} {erase ? activeClass : idleClass}"
						aria-label={$i18n.t('Eraser')}
						aria-pressed={erase}
						on:click={() => (erase = true)}
					>
						<Eraser className="size-3.5" />
					</button>
				</Tooltip>
				<input
					class="w-16 mx-1.5 h-1 rounded-lg appearance-none cursor-pointer bg-base-200 dark:bg-base-700 accent-base-900 dark:accent-base-0"
					type="range"
					min="4"
					max="160"
					bind:value={size}
					aria-label={$i18n.t('Brush size')}
				/>
				<Tooltip content={$i18n.t('Undo')}>
					<button
						type="button"
						class="{buttonClass} {idleClass}"
						aria-label={$i18n.t('Undo')}
						disabled={!maskCanUndo}
						on:click={() => maskEditor?.undo()}
					>
						<ArrowUturnLeft className="size-3.5" />
					</button>
				</Tooltip>
				<Tooltip content={$i18n.t('Clear')}>
					<button
						type="button"
						class="{buttonClass} {idleClass}"
						aria-label={$i18n.t('Clear')}
						disabled={!maskDirty}
						on:click={() => maskEditor?.clear()}
					>
						<Trash className="size-3.5" />
					</button>
				</Tooltip>
			{:else if mode === 'markup'}
				{#each markupTools as item (item.id)}
					<Tooltip content={item.label}>
						<button
							type="button"
							class="{buttonClass} {tool === item.id ? activeClass : idleClass}"
							aria-label={item.label}
							aria-pressed={tool === item.id}
							on:click={() => (tool = item.id)}
						>
							<svelte:component this={item.icon} className="size-3.5" />
						</button>
					</Tooltip>
				{/each}
				<Tooltip content={$i18n.t('Color')}>
					<label class="{buttonClass} {idleClass} cursor-pointer">
						<span class="size-3.5 rounded-full" style:background={color}></span>
						<input type="color" class="sr-only" bind:value={color} aria-label={$i18n.t('Color')} />
					</label>
				</Tooltip>
				<Tooltip content={$i18n.t('Eraser')}>
					<button
						type="button"
						class="{buttonClass} {tool === 'eraser' ? activeClass : idleClass}"
						aria-label={$i18n.t('Eraser')}
						aria-pressed={tool === 'eraser'}
						on:click={() => (tool = 'eraser')}
					>
						<Eraser className="size-3.5" />
					</button>
				</Tooltip>
				<Tooltip content={$i18n.t('Undo')}>
					<button
						type="button"
						class="{buttonClass} {idleClass}"
						aria-label={$i18n.t('Undo')}
						disabled={!markupCanUndo}
						on:click={() => markupEditor?.undo()}
					>
						<ArrowUturnLeft className="size-3.5" />
					</button>
				</Tooltip>
				<Tooltip content={$i18n.t('Redo')}>
					<button
						type="button"
						class="{buttonClass} {idleClass}"
						aria-label={$i18n.t('Redo')}
						disabled={!markupCanRedo}
						on:click={() => markupEditor?.redo()}
					>
						<ArrowUturnRight className="size-3.5" />
					</button>
				</Tooltip>
			{:else if canEdit}
				<Tooltip content={$i18n.t('Edit area')}>
					<button
						type="button"
						class="{buttonClass} {idleClass}"
						aria-label={$i18n.t('Edit area')}
						on:click={() => (mode = 'mask')}
					>
						<FrameSelect className="size-3.5" />
					</button>
				</Tooltip>
				<Tooltip content={$i18n.t('Markup')}>
					<button
						type="button"
						class="{buttonClass} {idleClass}"
						aria-label={$i18n.t('Markup')}
						on:click={() => (mode = 'markup')}
					>
						<EditPencil className="size-3.5" />
					</button>
				</Tooltip>
			{/if}
			{#if mode}
				<Tooltip content={$i18n.t('Done')}>
					<button
						type="button"
						class="{buttonClass} {idleClass}"
						aria-label={$i18n.t('Done')}
						disabled={saving || !(mode === 'mask' ? maskDirty : markupDirty)}
						on:click={done}
					>
						{#if saving}
							<Spinner className="size-3.5" />
						{:else}
							<Check className="size-3.5" />
						{/if}
					</button>
				</Tooltip>
				<Tooltip content={$i18n.t('Cancel')}>
					<button
						type="button"
						class="{buttonClass} {idleClass}"
						aria-label={$i18n.t('Cancel')}
						on:click={() => (mode = '')}
					>
						<XMark className="size-3.5" />
					</button>
				</Tooltip>
			{/if}
		</div>
	</div>
{/if}
