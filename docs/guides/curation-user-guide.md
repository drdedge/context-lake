# Curation user guide

For portfolio managers and analysts. No technical knowledge needed. For an overview of the whole product see the [README](../../README.md); stewards should also read [runbook 08](../runbooks/08-curation-operations.md).

## Using the wiki

The web app is a wiki: a list of pages on the left, the page in the middle, search at the top. A guided tour opens by itself the first time. The **question mark** in the top bar explains the page you are on and replays the tour.

- **Home:** what needs your attention, your teams, and every page you may read. Type in the filter box to narrow the list.
- **Pages** (the list on the left): grouped into organisation, funds, companies and so on. Open a section to see its pages.
- **A page:** a short description, the main facts in a table, and links to related pages. **Linked from** lists the pages that mention this one, and **Sources** shows where each fact came from. If sources disagree, a red note at the top says what about.
- **Topics:** each topic opens with a short list of what is inside. Browse by subject, such as credit or risk, when you know the theme but not the name. If your firm set up other lists, such as regions, they are tabs beside it. **Edit topics** on a page changes where it is filed, once a steward approves.
- **Graph:** a map of how pages relate, in groups. **Pages** sets how much shows: groups, the key pages of each, or every page. **Links** shows none, the main ones or all. Click a bubble to open that group, a dot to open its page, and drag either to move it. Red rings mark facts that disagree and need a look. Pages under **No topic yet** or **No links** are the ones to file or connect.
- **Inbox:** suggestions for you, changes waiting for approval, what you sent and what became of it, sources that disagree, what was added automatically, and facts not yet verified. Lists with something in them come first.
- **Rules:** the instructions your assistant reads at the start of every session, from the firm, your business unit, your team and you.
- **My notes:** your private notes and the pages you watch. Only you can see them.
- **Search:** press Ctrl+K (Cmd+K on a Mac) on any page to search everything you may read. You can combine subjects, such as "covenants United Kingdom": pages with all the words come first, wherever on the page they are, and topics count too. Pages with only some of the words follow, and say which.
- **Theme:** the sun or moon button in the top bar switches between light and dark.
- **Viewers** (stewards only, in the account menu): let someone read a team, a topic or the firm, for a set time, and end it again. Viewers cannot change anything.
- **Your account** (your initials, top right): connect your assistant, or see the wiki as it was on an earlier date.

## How to add a page

1. Choose **New page**, beside the list of pages.
2. Give it a title, say what it is about, and choose a kind and who can read it.
3. Choose **Send for approval**. The page appears once a steward of that team approves it. If you are the steward, approve it in your Inbox.

Pages about people's health, pay, performance or other private matters are refused, and so are passwords. If you work on the private side, only private-side colleagues can read your page.

## How to suggest a change to a page

Anyone in the firm can suggest a change to a fact on their own pages. If a team has only let you view its pages, you can read them but not suggest changes.

1. Open the page and choose **Edit**.
2. Use the pencil next to the fact, enter the new value and say why.
3. Choose **Send for review**. The page stays as it is until a steward approves.

Choose **History** to see every change to the page, who made it and what it replaced.

## Where to find a figure

Search for the figure, such as "fund AUM", or ask your assistant where it is. The data source page says where to get it, who owns it, which date to ask for, and which procedures use it. The wiki does not hold the figure itself. If you try to save one ("AUM is …") to a shared page, it is refused and you are shown the source. Limits and rules, such as a leverage cap, are fine.

If the page is out of date, suggest a change to the data source, not a new number.

## Procedures and profiles

A **procedure** says what starts a job, the data it needs, the steps, and who gets the result. A **profile** says what a team does, which systems and data it uses, and which teams it works with.

- Your own are private notes. Your assistant can draft them with you, and leaves questions where something is missing.
- When a procedure is ready, share it with your team. A team steward approves it. A steward can then propose the team's version to the business unit, and so on.
- If teammates have a similar procedure, your Inbox says how many, never who.
- Your profile never moves up. Your team has its own, and colleagues add to it.
- Shared pages name teams, roles and shared mailboxes, not people.

## What the assistant does with your notes

Your assistant (Claude Code, Codex, OpenCode or Pi) keeps notes about how you work: preferences, corrections, project decisions, where things live. With the plugin installed it saves these to your **personal layer** in the Enterprise Context Lake.

It looks after that layer for you. It saves, tidies, merges duplicates and removes notes you have replaced. It does not ask first, and it tells you in a line what it did. Nobody else can see your personal layer.

It also looks for notes that could help others. It rewrites them at a high level, with no names or personal detail, and proposes them one step at a time: you, then your team, then your business unit, then the firm.

## What moves up, and why

Only things a new colleague would need to know, and that will still be true in six months:

- how the team does something, such as where month-end files are published
- facts about a system, data source or process
- agreed conventions and decisions

The reason is simple. The wider layers reach every assistant on the team, so they should hold only solid, general knowledge.

What happens next depends on the layer:

- **Team:** it can be added straight away if it is a plain public fact, passes all checks, and either at least two teammates hold a similar note or you are a steward of that team. Otherwise team stewards review it.
- **Business unit and firm:** always reviewed by stewards.
- **Mandatory rules:** always reviewed by stewards, in the web app.
- **Anything near an information wall:** goes to compliance review, never automatic.

## What never moves up

Your assistant will not promote, and the lake will not accept into shared layers, anything in these groups:

- **Leavers:** resignations, garden leave, notice periods of named people.
- **Redundancy:** layoffs, headcount restructuring.
- **HR and performance:** reviews, ratings, performance plans, disciplinary matters, grievances, investigations.
- **Pay:** an individual's salary, bonus, carry or deferred pay.
- **Health:** medical matters, sick leave, mental health, disability.
- **Personal circumstances:** family, pregnancy, bereavement, relationships, immigration.
- **Legal matters about people:** tribunals, litigation, whistleblowing.
- **Inside information (MNPI):** anything that crossed an information wall.
- **Client confidential:** named client positions, mandates, fees.

Your assistant will keep such things personal, or will not save them at all. If a note mixes a sensitive detail with a useful general point, it may promote only the general point, without the person or the reason. If it is unsure, it will ask you.

Also never promoted: your personal preferences, and any secret such as a password, key or token.

## How corroboration works

Sometimes you will see "3 teammates hold a similar note". That is a **count only**.

- The lake compares notes only inside your team, and only in teams of three or more.
- You are never told who, and never shown what their notes say.
- Nobody sees yours either.
- Stewards do not see these counts.

The count is used for one thing: it helps a good idea in a team layer go in without waiting for a steward.

## How to approve or undo

- **Inbox** in the web app lists suggestions for you, changes waiting for your approval, what you sent and what became of it, sources that disagree, and what was added automatically.
- Ask your assistant ("anything in my curation inbox?") or open the web app. Approve it, or turn it down and say why. The person who sent it sees your reason under **Sent by you**, and can withdraw what is still waiting.
- Choose **See the change** to read the old and new wording and the reason before you decide.
- **Undo:** every change, including an automatic merge, can be undone from the Inbox or from the page's history. Stewards are told about each automatic merge.
- Approvals for mandatory rules, business unit, firm and wall-related changes happen only in the web app. If your assistant gives you a link, open it and decide there.

## How to get a token

1. Open the lake in your browser and sign in as usual.
2. Open your account menu (your initials, top right), choose **Connect your assistant** and create a token. Name it after your machine, such as `work-laptop`.
3. Copy it straight away. It is shown once. It lasts 90 days by default.
4. Ask your IT contact or follow the [plugin guide](../../plugin/README.md) to set `ECL_URL` and `ECL_TOKEN` for your assistant.

Treat the token like a password. Do not paste it into notes, chats or documents. If you lose it or share it by mistake, revoke it in the same panel and make a new one.

ChatGPT and claude.ai are not supported yet.
