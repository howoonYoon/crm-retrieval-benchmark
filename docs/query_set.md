# Core-answer Query Set

The benchmark contains 20 queries. Ten questions were revised in v2. Requester roles, categories and difficulty retain their original benchmark annotations. Only direct core-answer passages are gold. Useful prerequisites and implementation context are stored separately and receive no Recall/MRR credit.

`relevant_doc_ids`: scored core answers. `supplementary_doc_ids`: non-gold context. `excluded_doc_ids`: navigation or See Also blocks formerly labelled relevant. Broad `answer_aspects` are archived in the previous version; current evaluation reports document recall@5 and MRR@5 only.

Selection is independent of retrieval rank and has no artificial five-document cap. Questions with more than five valid core passages have a recall@5 ceiling. See [answers](query_answers.md) and [the explicit review](../data/raw/core_labels.json).

| id | question | requester | category | difficulty | core labels | non-gold context |
| --- | --- | --- | --- | --- | ---: | ---: |
| q01 | During Lead conversion, Salesforce displays a duplicate Account warning. What conditions can trigger this warning, and what records, field mappings, and duplicate rules should I check before making any changes? | sales_user | natural_language_task_description | easy | 4 | 0 |
| q02 | How can a Salesforce admin or developer merge duplicate Accounts, and what permissions are required? | marketing_user | exact_product_feature_lookup | easy | 4 | 0 |
| q03 | How do I make emails sent to a support address automatically create Cases in Salesforce? | service_operations_user | natural_language_task_description | easy | 3 | 2 |
| q04 | How can I configure Salesforce to send email warnings when governor limits are close to being exceeded? | crm_admin_or_developer | exact_product_feature_lookup | easy | 1 | 0 |
| q05 | How can one Contact be related to multiple Accounts when the same person works with more than one company? | sales_user | exact_product_feature_lookup | easy | 5 | 4 |
| q06 | How can a sales rep create multiple Quotes for one Opportunity so the customer can compare different product combinations and prices? | sales_user | exact_product_feature_lookup | easy | 1 | 15 |
| q07 | How can I update an Opportunity field before the record is saved without writing Apex? | crm_admin_or_developer | natural_language_task_description | medium | 2 | 0 |
| q08 | How can I use approved WhatsApp template messages in a Marketing Cloud customer journey? | marketing_user | natural_language_task_description | medium | 2 | 13 |
| q09 | Can the Profile object be updated using standard Apex DML operations? | crm_admin_or_developer | exact_product_feature_lookup | easy | 1 | 6 |
| q10 | How can I route work to a different queue based on agent availability? | service_operations_user | natural_language_task_description | medium | 4 | 8 |
| q11 | How should an admin calculate the total number of Salesforce Knowledge article versions when multiple versions and language translations are retained? | crm_admin_or_developer | natural_language_task_description | medium | 1 | 1 |
| q12 | How do I add logic so that when a Case is created or updated, a field on the related Account is also updated? | crm_admin_or_developer | natural_language_task_description | hard | 5 | 11 |
| q13 | How can I automatically synchronise selected Salesforce CRM objects and fields into Marketing Cloud data extensions on a regular schedule? | marketing_user | paraphrased_feature_discovery | medium | 2 | 1 |
| q14 | How can I create a new Data Extension containing only customers whose Country equals UK without writing SQL in Marketing Cloud? | marketing_user | exact_product_feature_lookup | medium | 1 | 2 |
| q15 | A custom field was added in the layout and deployed successfully, but it does not appear on the Account record page. What should I check? | crm_admin_or_developer | symptom_based_troubleshooting | medium | 5 | 12 |
| q16 | Within an existing Journey Builder journey, how can I identify customers who neither opened nor clicked a voucher email and route them to a follow-up mobile message? | marketing_user | paraphrased_feature_discovery | hard | 1 | 4 |
| q17 | A sales team uses a guided process that collects deal information and creates an Opportunity with related records. The admin needs to test several user input combinations, observe the execution path taken by the automation, and prevent test records from being permanently saved. Which Salesforce feature would help with this investigation? | crm_admin_or_developer | paraphrased_feature_discovery | hard | 2 | 1 |
| q18 | Which Salesforce data import tool should an admin use for high-volume data migration when both updates to existing records and data export are required? | crm_admin_or_developer | paraphrased_feature_discovery | medium | 2 | 1 |
| q19 | A Case automation implemented using an Apex trigger works for a few records but fails with governor limit errors during bulk updates. How should I investigate and redesign the trigger to handle large batches safely? | crm_admin_or_developer | symptom_based_troubleshooting | hard | 6 | 8 |
| q20 | A user can open Account records but the Edit option is unavailable for some customer accounts. What access settings should I investigate? | crm_admin_or_developer | symptom_based_troubleshooting | hard | 6 | 12 |
