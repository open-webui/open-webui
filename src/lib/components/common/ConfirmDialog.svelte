<script lang="ts">
	import DOMPurify from 'dompurify';

	import { onMount, getContext, createEventDispatcher, onDestroy, tick } from 'svelte';
	import { get } from 'svelte/store';
	import * as FocusTrap from 'focus-trap';
	import { mobile, settings } from '$lib/stores';
	import { matchKeybinding, Shortcut } from '$lib/shortcuts';

	const i18n = getContext<typeof import('$lib/i18n').default>('i18n');
	const dispatch = createEventDispatcher();

	import { fade } from 'svelte/transition';
	import { flyAndScale } from '$lib/utils/transitions';
	import { marked } from 'marked';
	import SensitiveInput from './SensitiveInput.svelte';
	import NativeSelect from './NativeSelect.svelte';

	export let title = '';
	export let message = '';
	export let markdown = false;

	export let cancelLabel: string | undefined = undefined;
	export let confirmLabel: string | undefined = undefined;
	export let confirmFirst = false;
	export let primaryAction: 'confirm' | 'cancel' = 'confirm';

	export let onConfirm = () => {};

	export let input = false;
	export let inputPlaceholder = '';
	export let inputValue = '';
	export let inputType = '';
	export let inputOptions: ({ label?: string; value: string } | string)[] = [];

	let _inputValue = inputValue;

	export let show = false;

	$: if (show) {
		init();
	}

	let backdropClick = false;
	let modalElement = null;
	let dialogElement: HTMLElement;
	let mounted = false;

	let focusTrap: FocusTrap.FocusTrap | null = null;
	let returnFocusTarget: HTMLElement | null = null;

	const handleFocusOutside = (event: FocusEvent) => {
		if (
			event.target instanceof HTMLElement &&
			!modalElement?.contains(event.target) &&
			!event.target.closest('[role="menu"], [role="listbox"], [data-dropdown]')
		) {
			returnFocusTarget = event.target;
		}
	};

	const getReturnFocus = (previous: HTMLElement | SVGElement) => {
		const target = previous.isConnected ? previous : (returnFocusTarget ?? previous);
		return get(mobile) && target.matches('input, textarea, [contenteditable="true"]')
			? false
			: target;
	};

	let previousOverflow: string | null = null;
	const restoreOverflow = () => {
		if (previousOverflow !== null) {
			document.body.style.overflow = previousOverflow;
			previousOverflow = null;
		}
	};

	const init = () => {
		_inputValue = inputValue;
	};

	const handleKeyDown = (event: KeyboardEvent) => {
		if (event.isComposing || event.keyCode === 229) return;
		if (
			event.key === 'Escape' ||
			($settings?.keyboardShortcuts !== false && matchKeybinding(event) === Shortcut.CLOSE_MODAL)
		) {
			cancelHandler();
		}

		if (event.key === 'Enter') {
			// let the focused control act on Enter itself
			const target = event.target;
			if (target instanceof Element && target.closest('a, button, textarea')) {
				return;
			}

			event.preventDefault();
			event.stopPropagation();
			confirmHandler();
		}
	};

	const confirmHandler = async () => {
		// A fullscreen embed hides the dialog, but keys still reach it.
		if (document.fullscreenElement?.matches('iframe')) return;

		show = false;
		await tick();
		await onConfirm();
		dispatch('confirm', _inputValue);
	};

	const cancelHandler = () => {
		show = false;
		dispatch('cancel');
	};

	onMount(() => {
		mounted = true;
	});

	$: if (mounted) {
		if (show && modalElement) {
			document.body.appendChild(modalElement);
			returnFocusTarget = null;
			const isMobile = get(mobile);
			focusTrap = FocusTrap.createFocusTrap(modalElement, {
				initialFocus: isMobile ? dialogElement : undefined,
				setReturnFocus: getReturnFocus,
				// The call window stays usable above the dialog.
				allowOutsideClick: (e) =>
					e.target instanceof Element && e.target.closest('#call-panel, [data-dropdown]') !== null
			});
			focusTrap.activate();

			window.addEventListener('keydown', handleKeyDown);
			window.addEventListener('focusin', handleFocusOutside, true);
			previousOverflow = document.body.style.overflow;
			document.body.style.overflow = 'hidden';
		} else if (modalElement) {
			focusTrap.deactivate();

			window.removeEventListener('keydown', handleKeyDown);
			window.removeEventListener('focusin', handleFocusOutside, true);
			document.body.removeChild(modalElement);

			restoreOverflow();
		}
	}

	onDestroy(() => {
		show = false;
		restoreOverflow();
		window.removeEventListener('keydown', handleKeyDown);
		window.removeEventListener('focusin', handleFocusOutside, true);
		if (focusTrap) {
			focusTrap.deactivate();
		}
		if (modalElement && modalElement.parentNode === document.body) {
			document.body.removeChild(modalElement);
		}
	});
</script>

{#if show}
	<!-- svelte-ignore a11y-click-events-have-key-events -->
	<!-- svelte-ignore a11y-no-static-element-interactions -->
	<div
		bind:this={modalElement}
		tabindex="-1"
		class="modal fixed top-0 end-0 start-0 bottom-0 bg-base-1000/60 w-full h-screen max-h-[100dvh] flex justify-center z-99999999 overflow-hidden overscroll-contain"
		in:fade|global={{ duration: 10 }}
		on:mousedown|capture={(e) => {
			backdropClick = e.button === 0 && e.target === e.currentTarget;
		}}
		on:mouseup|capture={(e) => {
			backdropClick =
				backdropClick && document.elementFromPoint(e.clientX, e.clientY) === e.currentTarget;
		}}
		on:click|self={() => {
			if (backdropClick) cancelHandler();
			backdropClick = false;
		}}
	>
		<div
			bind:this={dialogElement}
			role="dialog"
			aria-modal="true"
			aria-label={title !== '' ? title : $i18n.t('Confirm your action')}
			tabindex="-1"
			class="m-auto max-w-full w-[32rem] mx-2 bg-base-0 dark:bg-base-950 rounded-3xl max-h-[100dvh] overflow-y-auto scrollbar-hidden shadow-3xl border border-base-0 dark:border-base-900"
			in:flyAndScale|global
			on:mousedown={(e) => {
				e.stopPropagation();
			}}
		>
			<div class="px-5 py-5 flex flex-col">
				<h2 class="text-sm font-medium dark:text-base-200 mb-2.5">
					{#if title !== ''}
						{title}
					{:else}
						{$i18n.t('Confirm your action')}
					{/if}
				</h2>

				<slot>
					<div class=" text-sm text-base-500 flex-1">
						{#if message === ''}
							{$i18n.t('This action cannot be undone. Do you wish to continue?')}
						{:else if markdown}
							{@html DOMPurify.sanitize(marked.parse(message, { async: false }), {
								FORBID_TAGS: ['style', 'form'],
								FORBID_ATTR: ['style', 'class']
							})}
						{:else}
							{message}
						{/if}

						{#if input}
							{#if inputType === 'password'}
								<div
									class="w-full mt-2 rounded-lg px-4 py-2 text-sm dark:text-base-300 dark:bg-base-900"
								>
									<SensitiveInput
										id="event-confirm-input"
										placeholder={inputPlaceholder
											? inputPlaceholder
											: $i18n.t('Enter your message')}
										bind:value={_inputValue}
										required={true}
									/>
								</div>
							{:else if inputType === 'select' && inputOptions.length}
								<NativeSelect
									ariaLabel={inputPlaceholder ? inputPlaceholder : $i18n.t('Select an option')}
									className="w-full mt-2 rounded-lg py-2 px-4 text-sm dark:text-base-300 dark:bg-base-900 outline-hidden"
									bind:value={_inputValue}
									options={inputOptions}
									placeholder={inputPlaceholder ? inputPlaceholder : $i18n.t('Select an option')}
									required
								/>
							{:else}
								<textarea
									bind:value={_inputValue}
									aria-label={inputPlaceholder ? inputPlaceholder : $i18n.t('Enter your message')}
									placeholder={inputPlaceholder ? inputPlaceholder : $i18n.t('Enter your message')}
									class="w-full mt-2 rounded-lg px-4 py-2 text-sm dark:text-base-300 dark:bg-base-900 outline-hidden resize-none"
									rows="3"
									required
								/>
							{/if}
						{/if}
					</div>
				</slot>

				<div class="mt-5 flex justify-between gap-1.5">
					{#each confirmFirst ? ['confirm', 'cancel'] : ['cancel', 'confirm'] as action (action)}
						<button
							class="flex h-7 w-full items-center justify-center gap-1.5 rounded-lg px-2.5 text-xs font-normal transition disabled:opacity-60 {action ===
							primaryAction
								? 'bg-base-900 text-base-0 hover:bg-base-1000 dark:bg-base-100 dark:text-base-900 dark:hover:bg-base-0'
								: 'bg-base-100 hover:bg-base-100/70 text-base-800 dark:bg-base-850 dark:hover:bg-base-850/60 dark:text-base-0'}"
							class:confirm={action === 'confirm'}
							on:click={action === 'confirm' ? confirmHandler : cancelHandler}
							type="button"
						>
							{action === 'confirm'
								? (confirmLabel ?? $i18n.t('Confirm'))
								: (cancelLabel ?? $i18n.t('Cancel'))}
						</button>
					{/each}
				</div>
			</div>
		</div>
	</div>
{/if}

<style>
	/* Rapid clicks meant for an embed must not confirm a dialog that just appeared. */
	.confirm {
		animation: ignore-clicks 500ms;
	}

	@keyframes ignore-clicks {
		from,
		to {
			pointer-events: none;
		}
	}
</style>
