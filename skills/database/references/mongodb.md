# MongoDB

MongoDB accepts any shape unless you tell it otherwise. So the rules that a SQL table gives for free must be written down here.

Everything marked "tried" was run on MongoDB 9.0.9. The rest comes from the manual.

## One document, or two collections?

Design from the reads. List the screens and jobs that need this data, then:

| The related data | Do this |
|---|---|
| is always read with its parent, and has a known small limit | put it inside the parent |
| grows without a limit: comments, events, logs, orders of a user | own collection, with the parent's id and an index on it |
| is also read or changed alone | own collection |
| links many to many | ids on the side that you read most |
| is needed only as a name or picture in a list | keep the id, plus a small copy. Write the code that updates the copy. |

- **A list inside a document needs a limit.** One document can hold 16 MB. Tried with pushes of 1 MB each: number 17 was refused, and that record could grow no more. Long before that, each read loads the whole document. Aim for less than 1 MB, and far less for what you read often.
- To keep only the newest: `$push` with `$each`, `$sort` and `$slice`.
- Do not copy a SQL design one to one. If each page needs three `$lookup` steps, the data is split too far.
- Do not make one collection per day, customer or type. Use one collection with a field and an index.
- Large files go to file storage. Keep the address.

## Rules

- Add a `$jsonSchema` validator: required fields, types, allowed values, and `maxItems` for lists.
- `createCollection` does not change a collection that exists (error 48). Use `collMod`. It replaces the whole validator, so read the old one first and send both parts. If the app sets this up when it starts, it will also run on the live database at the next release. Say so in the plan.
- On a collection that has data: count the bad ones first with `find({ $nor: [ <validator> ] })`. Then start with `validationLevel: "moderate"`. Tried: a new bad document is refused, an old bad one can still be changed. So `moderate` and `strict` do not prove that the old ones are good. From 9.0 on, when all are clean, the level `constraint` checks every document and then guarantees it.
- A unique index works between documents, not inside one list. Tried: the same value went twice into one list. Use `uniqueItems: true` in the validator, and a condition in the update, such as `ids: { $ne: id }`. A list that may not grow past a number in the same document: `$expr: { $lte: [{ $size: "$ids" }, "$seats"] }`. Tried: both refused with error 121.
- "Only one per user" needs a **unique index**. Tried without it: two requests that first looked and then inserted stored two documents. With it, the second got error 11000. Catch that error, and do not send its number as the HTTP status.
- Before you build a unique index on data that exists, count the doubles. The build finds them only at its end.
- **Documents that delete themselves (TTL index):** one without the date, or with the date as text, stays for ever, without an error. Require a real date in the validator. It can run late, so if an expired one must not be seen, filter by date too. A new TTL index on old data starts a huge delete: clear in batches first.
- A unique index treats a missing field as `null`. Tried: one missing and one `null` already clash. If the field is optional, add `partialFilterExpression: { field: { $type: "string" } }`.
- Money is whole cents, or `Decimal128`. Not a plain number with a point. Tried: 0.1 added ten times gives 0.9999999999999999.
- Dates are `Date`, not text.
- **Types must match.** Tried: a search for the number `5` does not find the text `"5"`, and gives no error. The same goes for an `ObjectId` and its text. So an id that points to another collection has exactly its type.

## Different shapes over time

- A new optional field needs nothing. Old code ignores it.
- A rename, a new type or a new structure needs a `schemaVersion` field. The code reads both versions, a job changes the old ones in batches, and only then the old reader goes away.
- Before a change, count which shapes exist. Old documents often differ from the model in the code.
- `find({ x: null })` also returns documents without `x`.

## Queries

- **Index order: equal, sort, range.** If the range leaves very few documents, range before sort can be better. Try both. Tried with 50,000 documents and a limit of 10: without an index it read 50,000 documents, with `{ customer: 1, at: -1 }` it read 10.
- Check with `.explain("executionStats")`: `totalDocsExamined` should be close to `nReturned`. `COLLSCAN` means it read everything.
- In an aggregation, put `$match` first, and `$limit` right after `$sort`. `$project` at the end is enough.
- `$lookup` needs an index on `foreignField`. Without one it can read the whole other collection for each document. Tried with 1,000 into 2,000: 322 ms without, 10 ms with.
- Name the fields that you want. A document can be large.
- Several documents by id: one `find({ _id: { $in: ids } })`. Many writes: one `bulkWrite`.
- `/^smith/` can use an index. `/smith/i` cannot do so well: use a collation or a search index.
- No `$where` and no JavaScript in queries. Never pass a request value straight into a filter. Tried: `{"customer": {"$ne": null}}` in a request changed the record of somebody else. Check that it is text or a number first.
- Remove an index in two steps: hide it, wait through a full work cycle, then drop it.

## Writes

- One document changes as a whole or not at all. So put what must change together in one document.
- Put the condition in the update: `updateOne({ _id, stock: { $gt: 0 } }, { $inc: { stock: -1 } })`. `modifiedCount` is 0 when sold out.
- Do not load, change and save the whole document. It wipes out what somebody else saved in between.
- Several documents that must change together: a transaction. It needs a replica set. Keep it short, and give every operation the `session`. Do not build an index at a busy time: the build and open transactions wait for each other. Tried: an operation without it stayed when the rest was undone.
- **A transaction alone does not protect a limit over many documents.** Tried with 40 refunds of 100 at once on a payment of 1,000: 4,000 went back. Two transactions that only add new documents do not see each other. Write to the parent first, such as `$inc` on a counter in the payment. Then one of them must wait and try again: 1,000 went back. Use `withTransaction`, which tries again by itself. Often simpler: keep the total in the parent, and change it with a condition.

## Connections

- One `MongoClient` for the whole process. It holds the pool. In serverless, make it outside the handler.
- Tried: 20 new clients took the server from 41 connections to 81. They stayed until the clients were closed.
- You do not return a connection by hand: each operation does. What holds one is a cursor that nobody finishes, a long transaction, or a change stream. Close them in `finally`. Tried: 20 failed requests that did not end their transaction left 20 open, and they blocked other writes until the server ended them after 60 seconds.
- In the Node driver, `waitQueueTimeoutMS` and `maxIdleTimeMS` are 0, which means no limit. Set both. `maxPoolSize` is 100 for each client and each server.
- Give slow queries a limit with `maxTimeMS`.
- `client.close()` belongs at the end of a script and in the shutdown of a server. Not in a request.

## Where this comes from

The advice on embedding, size, validation, versions, index order and pools follows [MongoDB's own agent skills](https://github.com/mongodb/agent-skills) (Apache-2.0) and the MongoDB manual. The words are ours, and we ran the parts marked "tried".
