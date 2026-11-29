// Task form: send a task for clarification, and reply when you are the person asked.
(() => {
	const STATUS = "Need Clarification";
	const CANNOT_REQUEST = ["Completed", "Cancelled", "Template", STATUS];
	const METHOD = "trustbit_theme.task_clarification";

	const full_name = (user) => frappe.user_info(user).fullname || user;

	const save_first = (frm) => {
		if (!frm.is_dirty()) return false;
		frappe.msgprint(__("Please save the task first."));
		return true;
	};

	const ATTACHMENTS_FIELD = { fieldname: "attachments", fieldtype: "HTML" };

	// Files picked in the popup are uploaded unattached and private; the server attaches them to
	// the task on Send. Files left behind by a closed or cancelled popup are deleted again.
	const setup_attachments = (dialog) => {
		const files = [];
		let sent = false;
		const $wrapper = dialog.fields_dict.attachments.$wrapper;
		const esc = frappe.utils.escape_html;

		const remove_upload = (name) =>
			frappe.call({ method: "frappe.client.delete", args: { doctype: "File", name } });

		const render = () => {
			const list = files
				.map(
					(file, index) => `
					<div class="flex align-center justify-between" style="gap: 8px; padding: 4px 0;">
						<a href="${esc(file.file_url)}" target="_blank" rel="noopener noreferrer"
							class="ellipsis" title="${esc(file.file_name)}">
							${frappe.utils.icon("attachment", "xs")} ${esc(file.file_name)}
						</a>
						<button type="button" class="btn btn-xs btn-link text-muted remove-attachment"
							data-index="${index}" title="${esc(__("Remove"))}">
							${frappe.utils.icon("close", "xs")}
						</button>
					</div>`
				)
				.join("");
			$wrapper.html(`
				<div class="form-group">
					<label class="control-label">${esc(__("Attachments"))}</label>
					<div>${list}</div>
					<button type="button" class="btn btn-xs btn-default add-attachment">
						${frappe.utils.icon("attachment", "xs")} ${esc(__("Add Attachment"))}
					</button>
				</div>`);
		};

		$wrapper.on("click", ".add-attachment", () => {
			new frappe.ui.FileUploader({
				allow_multiple: true,
				// Existing library files belong to others and can't be attached from here.
				disable_file_browser: true,
				allow_toggle_private: false,
				on_success: (file) => {
					files.push(file);
					render();
				},
			});
		});
		$wrapper.on("click", ".remove-attachment", (event) => {
			const [file] = files.splice(Number($(event.currentTarget).data("index")), 1);
			render();
			if (file) remove_upload(file.name);
		});

		const base_onhide = dialog.onhide;
		dialog.onhide = () => {
			base_onhide?.();
			if (!sent) files.splice(0).forEach((file) => remove_upload(file.name));
		};

		render();
		return {
			names: () => files.map((file) => file.name),
			mark_sent: () => {
				sent = true;
			},
		};
	};

	const show_request_dialog = (frm) => {
		if (save_first(frm)) return;
		const creator = frm.doc.owner === frappe.session.user ? "" : frm.doc.owner;
		const dialog = new frappe.ui.Dialog({
			title: __("Need Clarification"),
			fields: [
				{
					fieldname: "user",
					fieldtype: "Link",
					options: "User",
					label: __("Ask"),
					reqd: 1,
					default: creator,
					description: __("The task creator is selected by default."),
					get_query: () => ({ filters: { enabled: 1 } }),
				},
				{
					fieldname: "question",
					fieldtype: "Small Text",
					label: __("What needs clarification?"),
					reqd: 1,
				},
				ATTACHMENTS_FIELD,
			],
			primary_action_label: __("Send"),
			primary_action: (values) => {
				frappe.call({
					method: `${METHOD}.request_clarification`,
					args: {
						task: frm.doc.name,
						user: values.user,
						question: values.question,
						attachments: attachments.names(),
					},
					freeze: true,
					callback: () => {
						attachments.mark_sent();
						dialog.hide();
						frm.reload_doc();
						frappe.show_alert({ message: __("Sent for clarification"), indicator: "green" });
					},
				});
			},
		});
		const attachments = setup_attachments(dialog);
		dialog.show();
	};

	const show_reply_dialog = (frm) => {
		if (save_first(frm)) return;
		const dialog = new frappe.ui.Dialog({
			title: __("Reply to Clarification"),
			fields: [
				{
					fieldname: "question_display",
					fieldtype: "Small Text",
					label: __("Question"),
					read_only: 1,
					default: frm.doc.clarification_question || __("No question was added."),
				},
				{ fieldname: "reply", fieldtype: "Small Text", label: __("Your Reply"), reqd: 1 },
				ATTACHMENTS_FIELD,
			],
			primary_action_label: __("Send Reply"),
			primary_action: (values) => {
				frappe.call({
					method: `${METHOD}.reply_clarification`,
					args: { task: frm.doc.name, reply: values.reply, attachments: attachments.names() },
					freeze: true,
					callback: () => {
						attachments.mark_sent();
						dialog.hide();
						frm.reload_doc();
						frappe.show_alert({ message: __("Reply sent"), indicator: "green" });
					},
				});
			},
		});
		const attachments = setup_attachments(dialog);
		dialog.show();
	};

	frappe.ui.form.on("Task", {
		refresh(frm) {
			if (frm.is_new()) return;

			if (frm.doc.status === STATUS && frm.doc.clarification_requested_from) {
				const asked = frm.doc.clarification_requested_from;
				const question = frm.doc.clarification_question;
				const message = __("Waiting for clarification from {0}", [
					frappe.utils.escape_html(full_name(asked)),
				]);
				frm.set_intro(
					question
						? `${message}:<br>${frappe.utils.escape_html(question).replace(/\r?\n/g, "<br>")}`
						: message,
					"yellow"
				);
				if (asked === frappe.session.user) {
					frm.add_custom_button(__("Reply"), () => show_reply_dialog(frm));
				}
			} else if (frm.perm[0]?.write && !CANNOT_REQUEST.includes(frm.doc.status)) {
				frm.add_custom_button(__("Need Clarification"), () => show_request_dialog(frm));
			}
		},
	});
})();
