import "@stdlib/deploy";

struct EscrowRecord {
    buyer: Address;
    seller: Address;
    amount: Int as coins;
    status: Int as uint8; // 0 = LOCKED, 1 = RELEASED, 2 = DISPUTED, 3 = REFUNDED
}

message DepositEscrow {
    orderIdHash: Int as uint256;
    seller: Address;
}

message ReleaseEscrow {
    orderIdHash: Int as uint256;
}

message DisputeEscrow {
    orderIdHash: Int as uint256;
}

message ResolveDispute {
    orderIdHash: Int as uint256;
    refundBps: Int as uint16; // 0..10000 (10000 = 100% refund to buyer)
}

contract XchangeEscrow with Deployable {
    arbiter: Address;
    orders: map<Int, EscrowRecord>;

    init(arbiter: Address) {
        self.arbiter = arbiter;
    }

    receive(msg: DepositEscrow) {
        let ctx: Context = context();
        require(ctx.value > ton("0.05"), "Minimum deposit is 0.05 TON");
        require(self.orders.get(msg.orderIdHash) == null, "Order already exists");

        self.orders.set(msg.orderIdHash, EscrowRecord{
            buyer: ctx.sender,
            seller: msg.seller,
            amount: ctx.value,
            status: 0
        });
    }

    receive(msg: ReleaseEscrow) {
        let recOpt: EscrowRecord? = self.orders.get(msg.orderIdHash);
        require(recOpt != null, "Order not found");
        let rec: EscrowRecord = recOpt!!;
        require(rec.status == 0, "Order not in LOCKED state");

        let sender: Address = sender();
        require(sender == rec.buyer || sender == self.arbiter, "Only buyer or arbiter can release");

        rec.status = 1;
        self.orders.set(msg.orderIdHash, rec);

        send(SendParameters{
            to: rec.seller,
            value: rec.amount,
            mode: SendIgnoreErrors,
            body: "Xchange Escrow Released".asComment()
        });
    }

    receive(msg: DisputeEscrow) {
        let recOpt: EscrowRecord? = self.orders.get(msg.orderIdHash);
        require(recOpt != null, "Order not found");
        let rec: EscrowRecord = recOpt!!;
        require(rec.status == 0, "Order not in LOCKED state");

        let sender: Address = sender();
        require(sender == rec.buyer || sender == rec.seller, "Only buyer or seller can dispute");

        rec.status = 2;
        self.orders.set(msg.orderIdHash, rec);
    }

    receive(msg: ResolveDispute) {
        require(sender() == self.arbiter, "Only arbiter can resolve disputes");
        require(msg.refundBps <= 10000, "Invalid bps");

        let recOpt: EscrowRecord? = self.orders.get(msg.orderIdHash);
        require(recOpt != null, "Order not found");
        let rec: EscrowRecord = recOpt!!;
        require(rec.status == 2, "Order not in DISPUTED state");

        let buyerAmount: Int = (rec.amount * msg.refundBps) / 10000;
        let sellerAmount: Int = rec.amount - buyerAmount;

        rec.status = msg.refundBps == 10000 ? 3 : 1;
        self.orders.set(msg.orderIdHash, rec);

        if (buyerAmount > 0) {
            send(SendParameters{
                to: rec.buyer,
                value: buyerAmount,
                mode: SendIgnoreErrors,
                body: "Xchange Dispute Refund".asComment()
            });
        }
        if (sellerAmount > 0) {
            send(SendParameters{
                to: rec.seller,
                value: sellerAmount,
                mode: SendIgnoreErrors,
                body: "Xchange Dispute Settlement".asComment()
            });
        }
    }

    get fun order(orderIdHash: Int): EscrowRecord? {
        return self.orders.get(orderIdHash);
    }

    get fun arbiter(): Address {
        return self.arbiter;
    }
}
