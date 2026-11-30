<script lang="ts">
	import { getContext } from 'svelte';
	import { marked } from 'marked';
	import DOMPurify from 'dompurify';

	import Modal from './common/Modal.svelte';
	import Spinner from './common/Spinner.svelte';
	import LockClosed from './icons/LockClosed.svelte';

	const i18n = getContext('i18n');

	export let show = false;

	let agreementContent = '';
	let loading = false;

	// 고지문은 static/agreement.md 에서 읽는다 — 문구 수정은 그 파일만 바꾸면 된다.
	const init = async () => {
		loading = true;
		try {
			const res = await fetch('/agreement.md');
			if (res.ok) {
				const text = await res.text();
				agreementContent = DOMPurify.sanitize(marked.parse(text) as string);
			} else {
				agreementContent = 'Failed to load agreement content.';
			}
		} catch (e) {
			console.error(e);
			agreementContent = 'Error loading agreement content.';
		} finally {
			loading = false;
		}
	};

	$: if (show) {
		init();
	}

	const handleAgree = () => {
		localStorage.setItem('agreedToTerms', 'true');
		show = false;
	};
</script>

<Modal bind:show size="md" dismissible={false} ariaLabel={$i18n.t('Agreement')}>
	<div class="flex max-h-[min(42rem,calc(100dvh-3rem))] flex-col">
		<div class="flex shrink-0 items-center gap-2.5 px-5 pt-4 pb-3">
			<div
				class="flex size-7 shrink-0 items-center justify-center rounded-lg bg-base-100 text-base-600 dark:bg-base-850 dark:text-base-300"
			>
				<LockClosed className="size-3.5" strokeWidth="1.8" />
			</div>
			<h1 class="text-sm font-medium text-base-900 dark:text-base-0">
				{$i18n.t('Agreement')}
			</h1>
		</div>

		<div class="min-h-0 flex-1 overflow-y-auto px-5 pb-4">
			{#if loading && !agreementContent}
				<div class="flex h-40 items-center justify-center">
					<Spinner className="size-5" />
				</div>
			{:else}
				<!-- 고지문(마크다운) 표시 규칙: 첫 문단 = 제목, 번호 목록 = 항목, 하위 목록 = 세부 내용, 마지막 문단 = 안내 -->
				<div
					class="agreement-content break-keep text-[0.8125rem] leading-[1.4rem] text-base-600 dark:text-base-400
						[&>p:first-child]:mb-4 [&>p:first-child]:text-[0.9375rem] [&>p:first-child]:leading-6 [&>p:first-child]:font-medium [&>p:first-child]:text-base-900 dark:[&>p:first-child]:text-base-0
						[&_ol]:m-0 [&_ol]:list-decimal [&_ol]:pl-5 [&_ol>li]:mt-3.5 [&_ol>li]:pl-1 [&_ol>li]:marker:font-medium [&_ol>li]:marker:text-base-400 dark:[&_ol>li]:marker:text-base-500
						[&_strong]:font-medium [&_strong]:text-base-900 dark:[&_strong]:text-base-100
						[&_ul]:m-0 [&_ul]:mt-1 [&_ul]:list-none [&_ul]:pl-0 [&>ul]:pl-6 [&_ul>li]:mt-0.5
						[&>p:last-child:not(:first-child)]:mt-5 [&>p:last-child:not(:first-child)]:rounded-xl [&>p:last-child:not(:first-child)]:bg-base-50 [&>p:last-child:not(:first-child)]:px-3.5 [&>p:last-child:not(:first-child)]:py-2.5 [&>p:last-child:not(:first-child)]:text-xs [&>p:last-child:not(:first-child)]:leading-5 dark:[&>p:last-child:not(:first-child)]:bg-base-850"
				>
					{@html agreementContent}
				</div>
			{/if}
		</div>

		<div
			class="flex shrink-0 justify-end border-t border-base-100 px-5 py-3 dark:border-base-850"
		>
			<button
				type="button"
				on:click={handleAgree}
				class="flex h-8 shrink-0 items-center justify-center rounded-lg bg-base-900 px-4 text-[0.8125rem] font-medium text-base-0 transition hover:bg-base-1000 dark:bg-base-100 dark:text-base-900 dark:hover:bg-base-0"
			>
				동의하기
			</button>
		</div>
	</div>
</Modal>
