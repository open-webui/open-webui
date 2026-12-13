import type { RendererObject } from 'marked';

/** Renders GFM task lists the way the rich text editor's task list nodes parse them. */
export const taskListRenderer: RendererObject = {
	list({ items, ordered, start }) {
		const body = items.map((item) => this.listitem(item)).join('');
		const isTaskList = body.includes('data-checked=');

		if (isTaskList) {
			return `<ul data-type="taskList">${body}</ul>`;
		}

		const type = ordered ? 'ol' : 'ul';
		const startatt = ordered && start !== 1 ? ` start="${start}"` : '';
		return `<${type}${startatt}>${body}</${type}>`;
	},

	listitem({ tokens, task, checked }) {
		const text = this.parser.parse(tokens);
		if (task) {
			const checkedAttr = checked ? 'true' : 'false';
			return `<li data-type="taskItem" data-checked="${checkedAttr}">${text}</li>`;
		}
		return `<li>${text}</li>`;
	}
};
