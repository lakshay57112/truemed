CREATE RANGE INDEX `ban_id` FOR (n:`BannedCombo`) ON (n.`id`);
CREATE RANGE INDEX `brand_id` FOR (n:`Brand`) ON (n.`id`);
CREATE FULLTEXT INDEX `brand_names` FOR (n:`Brand`) ON EACH [n.`name`] OPTIONS {indexConfig: {`fulltext.analyzer`: 'standard-no-stop-words',`fulltext.eventually_consistent`: false}};
CREATE RANGE INDEX `ceiling_id` FOR (n:`CeilingPrice`) ON (n.`id`);
CREATE RANGE INDEX `generic_code` FOR (n:`Generic`) ON (n.`code`);
CREATE FULLTEXT INDEX `generic_names` FOR (n:`Generic`) ON EACH [n.`name`] OPTIONS {indexConfig: {`fulltext.analyzer`: 'standard-no-stop-words',`fulltext.eventually_consistent`: false}};
CREATE RANGE INDEX `maker_name` FOR (n:`Manufacturer`) ON (n.`name`);
CREATE RANGE INDEX `salt_name` FOR (n:`Salt`) ON (n.`name`);
CREATE FULLTEXT INDEX `salt_names` FOR (n:`Salt`) ON EACH [n.`name`] OPTIONS {indexConfig: {`fulltext.analyzer`: 'standard-no-stop-words',`fulltext.eventually_consistent`: false}};
