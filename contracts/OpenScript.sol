// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

/// @title OpenScript - patient-held prescriptions with on-chain anti-double-dispensing
/// @notice The prescription content (drug, dose, patient name) stays OFF-chain with the patient.
///         On-chain we keep only: a hash of that content, who issued it, who it belongs to,
///         how much is left, refill timing rules and status. Any registered pharmacy can
///         verify and dispense, so the prescription is not locked to one pharmacy or one state.
contract OpenScript {
    // ------------------------------------------------------------------
    // Roles
    // ------------------------------------------------------------------

    address public admin; // regulator role (e.g. a state board). In the demo: Igor.

    struct Doctor {
        bool registered;
        bool active;
        bytes32 codeHash; // keccak256(abi.encodePacked(doctorAddress, code)), never the code itself
        string name;
        string licenseState; // e.g. "NY"
    }

    struct Pharmacy {
        bool registered;
        bool active;
        string name;
        string state; // e.g. "NJ"
    }

    mapping(address => Doctor) public doctors;
    mapping(address => Pharmacy) public pharmacies;
    address[] public doctorList;
    address[] public pharmacyList;

    // ------------------------------------------------------------------
    // Prescriptions
    // ------------------------------------------------------------------

    enum Status { None, Active, Revoked, Completed }

    struct Prescription {
        address doctor;
        address patient;          // patient's wallet (ideally a fresh one per prescription)
        bytes32 contentHash;      // keccak256 of the off-chain prescription document
        bool controlled;          // controlled substance flag
        Status status;
        uint32 totalQty;          // total units over the life of the prescription
        uint32 remainingQty;
        uint32 qtyPerPeriod;      // max units per refill period (e.g. 30 pills / 30 days)
        uint32 periodSeconds;     // refill period length (0 = no timing limit)
        uint64 issuedAt;
        uint64 expiresAt;
        uint64 periodStart;       // start of the current refill period
        uint32 dispensedInPeriod; // units already dispensed in the current period
        uint256 replaces;         // id of the prescription this one replaces (0 = none)
        uint8 flagCount;          // pharmacist concern flags
    }

    uint256 public nextId = 1;
    mapping(uint256 => Prescription) internal prescriptions;
    mapping(address => uint256[]) private _byPatient;
    mapping(address => uint256[]) private _byDoctor;

    /// rxId => delegate => allowed to pick up on the patient's behalf
    mapping(uint256 => mapping(address => bool)) public delegates;

    /// pickup authorizations already used (prevents a screenshot of the QR being reused)
    mapping(bytes32 => bool) public usedPickups;

    // ------------------------------------------------------------------
    // Events (public audit trail, readable by state monitoring programs)
    // ------------------------------------------------------------------

    event AdminTransferred(address indexed previousAdmin, address indexed newAdmin);
    event DoctorSet(address indexed doctor, string name, string licenseState, bool active);
    event PharmacySet(address indexed pharmacy, string name, string state, bool active);
    event PrescriptionIssued(uint256 indexed id, address indexed doctor, address indexed patient, bytes32 contentHash, bool controlled, uint256 replaces);
    event Dispensed(uint256 indexed id, address indexed pharmacy, address pickedUpBy, uint32 qty, uint32 remainingQty);
    event Revoked(uint256 indexed id, address indexed by);
    event Flagged(uint256 indexed id, address indexed pharmacy, uint8 reasonCode);
    event DelegateSet(uint256 indexed id, address indexed delegate, bool allowed);

    // ------------------------------------------------------------------
    // Modifiers
    // ------------------------------------------------------------------

    modifier onlyAdmin() {
        require(msg.sender == admin, "Only admin");
        _;
    }

    modifier onlyActiveDoctor() {
        require(doctors[msg.sender].active, "Not an active doctor");
        _;
    }

    modifier onlyActivePharmacy() {
        require(pharmacies[msg.sender].active, "Not an active pharmacy");
        _;
    }

    constructor() {
        admin = msg.sender;
        emit AdminTransferred(address(0), msg.sender);
    }

    // ------------------------------------------------------------------
    // Admin (regulator) functions
    // ------------------------------------------------------------------

    function transferAdmin(address newAdmin) external onlyAdmin {
        require(newAdmin != address(0), "Zero address");
        emit AdminTransferred(admin, newAdmin);
        admin = newAdmin;
    }

    /// @param codeHash keccak256(abi.encodePacked(doctorAddress, code)). Computed off-chain.
    function setDoctor(address doctor, string calldata name, string calldata licenseState, bytes32 codeHash, bool active)
        external
        onlyAdmin
    {
        require(doctor != address(0), "Zero address");
        require(codeHash != bytes32(0), "Missing code hash");
        Doctor storage d = doctors[doctor];
        if (!d.registered) {
            d.registered = true;
            doctorList.push(doctor);
        }
        d.active = active;
        d.codeHash = codeHash;
        d.name = name;
        d.licenseState = licenseState;
        emit DoctorSet(doctor, name, licenseState, active);
    }

    /// Suspend or reactivate a doctor. A suspended doctor's prescriptions stop being dispensable at once.
    function setDoctorActive(address doctor, bool active) external onlyAdmin {
        Doctor storage d = doctors[doctor];
        require(d.registered, "Unknown doctor");
        d.active = active;
        emit DoctorSet(doctor, d.name, d.licenseState, active);
    }

    function setPharmacy(address pharmacy, string calldata name, string calldata state, bool active) external onlyAdmin {
        require(pharmacy != address(0), "Zero address");
        Pharmacy storage p = pharmacies[pharmacy];
        if (!p.registered) {
            p.registered = true;
            pharmacyList.push(pharmacy);
        }
        p.active = active;
        p.name = name;
        p.state = state;
        emit PharmacySet(pharmacy, name, state, active);
    }

    // ------------------------------------------------------------------
    // Doctor functions
    // ------------------------------------------------------------------

    /// @notice Issue a prescription. The 6-character code is a simulated second factor:
    ///         calldata is public, so in production the wallet signature alone (or a ZK proof)
    ///         would carry this check.
    function issue(
        address patient,
        bytes32 contentHash,
        bool controlled,
        uint32 totalQty,
        uint32 qtyPerPeriod,
        uint32 periodSeconds,
        uint64 validForSeconds,
        uint256 replacesId,
        string calldata code
    ) external onlyActiveDoctor returns (uint256 id) {
        require(keccak256(abi.encodePacked(msg.sender, code)) == doctors[msg.sender].codeHash, "Wrong doctor code");
        require(patient != address(0), "Zero patient");
        require(contentHash != bytes32(0), "Missing content hash");
        require(totalQty > 0, "Quantity must be > 0");
        require(qtyPerPeriod > 0 && qtyPerPeriod <= totalQty, "Bad quantity per period");
        require(validForSeconds > 0, "Missing validity");

        if (replacesId != 0) _retire(replacesId);
        id = _store(patient, contentHash, controlled, totalQty, qtyPerPeriod, periodSeconds, validForSeconds, replacesId);
    }

    function _retire(uint256 replacesId) internal {
        Prescription storage old = prescriptions[replacesId];
        require(old.doctor == msg.sender, "Can only replace your own prescription");
        if (old.status == Status.Active) {
            old.status = Status.Revoked;
            emit Revoked(replacesId, msg.sender);
        }
    }

    function _store(
        address patient,
        bytes32 contentHash,
        bool controlled,
        uint32 totalQty,
        uint32 qtyPerPeriod,
        uint32 periodSeconds,
        uint64 validForSeconds,
        uint256 replacesId
    ) internal returns (uint256 id) {
        id = nextId++;
        Prescription storage rx = prescriptions[id];
        rx.doctor = msg.sender;
        rx.patient = patient;
        rx.contentHash = contentHash;
        rx.controlled = controlled;
        rx.status = Status.Active;
        rx.totalQty = totalQty;
        rx.remainingQty = totalQty;
        rx.qtyPerPeriod = qtyPerPeriod;
        rx.periodSeconds = periodSeconds;
        rx.issuedAt = uint64(block.timestamp);
        rx.expiresAt = uint64(block.timestamp) + validForSeconds;
        rx.replaces = replacesId;

        _byPatient[patient].push(id);
        _byDoctor[msg.sender].push(id);

        emit PrescriptionIssued(id, msg.sender, patient, contentHash, controlled, replacesId);
    }

    /// Doctor who issued it (or the admin) can cancel at any time.
    function revoke(uint256 id) external {
        Prescription storage rx = prescriptions[id];
        require(rx.status == Status.Active, "Not active");
        require(msg.sender == rx.doctor || msg.sender == admin, "Not allowed");
        rx.status = Status.Revoked;
        emit Revoked(id, msg.sender);
    }

    // ------------------------------------------------------------------
    // Patient functions
    // ------------------------------------------------------------------

    /// Let a caregiver (parent, child, friend) pick up on the patient's behalf.
    function setDelegate(uint256 id, address delegate, bool allowed) external {
        require(prescriptions[id].patient == msg.sender, "Only the patient");
        require(delegate != address(0) && delegate != msg.sender, "Bad delegate");
        delegates[id][delegate] = allowed;
        emit DelegateSet(id, delegate, allowed);
    }

    // ------------------------------------------------------------------
    // Pharmacy functions
    // ------------------------------------------------------------------

    /// @notice The message a patient (or delegate) signs, gas-free, to generate the pickup QR code.
    function pickupMessageHash(uint256 id, uint64 deadline, bytes32 nonce) public view returns (bytes32) {
        return keccak256(abi.encodePacked("OpenScript pickup", address(this), block.chainid, id, deadline, nonce));
    }

    /// @notice Dispense `qty` units. Requires a fresh pickup signature from the patient or a delegate.
    function dispense(uint256 id, uint32 qty, uint64 deadline, bytes32 nonce, bytes calldata signature)
        external
        onlyActivePharmacy
    {
        Prescription storage rx = prescriptions[id];

        // 1. Pickup authorization: signed by the patient or a delegate, not expired, not reused
        require(block.timestamp <= deadline, "Pickup QR expired");
        bytes32 msgHash = pickupMessageHash(id, deadline, nonce);
        require(!usedPickups[msgHash], "Pickup QR already used");
        address signer = _recover(_toEthSigned(msgHash), signature);
        require(signer == rx.patient || delegates[id][signer], "QR not signed by patient or delegate");
        usedPickups[msgHash] = true;

        // 2. Prescription rules
        string memory reason = _checkDispensable(rx, qty);
        require(bytes(reason).length == 0, reason);

        // 3. Refill period accounting (supports partial fills across pharmacies)
        if (rx.periodSeconds > 0 && (rx.periodStart == 0 || block.timestamp >= rx.periodStart + rx.periodSeconds)) {
            rx.periodStart = uint64(block.timestamp);
            rx.dispensedInPeriod = 0;
        }
        rx.dispensedInPeriod += qty;
        rx.remainingQty -= qty;
        if (rx.remainingQty == 0) rx.status = Status.Completed;

        emit Dispensed(id, msg.sender, signer, qty, rx.remainingQty);
    }

    /// A pharmacist can raise a concern. It does not block dispensing (that is the next
    /// pharmacist's professional call) but every pharmacy sees it. Reason codes are generic,
    /// never clinical details: 1 = suspected forgery, 2 = suspicious pattern, 3 = dosing concern, 4 = other.
    function flag(uint256 id, uint8 reasonCode) external onlyActivePharmacy {
        Prescription storage rx = prescriptions[id];
        require(rx.status != Status.None, "Unknown prescription");
        require(reasonCode >= 1 && reasonCode <= 4, "Bad reason code");
        if (rx.flagCount < type(uint8).max) rx.flagCount++;
        emit Flagged(id, msg.sender, reasonCode);
    }

    // ------------------------------------------------------------------
    // Views
    // ------------------------------------------------------------------

    function getPrescription(uint256 id) external view returns (Prescription memory) {
        return prescriptions[id];
    }

    /// Pre-check used by the pharmacy screen. Empty string means OK.
    function checkDispensable(uint256 id, uint32 qty) external view returns (string memory) {
        return _checkDispensable(prescriptions[id], qty);
    }

    /// Units available right now, given the refill period rules.
    function availableNow(uint256 id) public view returns (uint32) {
        Prescription storage rx = prescriptions[id];
        if (rx.status != Status.Active || block.timestamp > rx.expiresAt || !doctors[rx.doctor].active) return 0;
        uint32 periodLeft = rx.qtyPerPeriod;
        if (rx.periodSeconds > 0 && rx.periodStart != 0 && block.timestamp < rx.periodStart + rx.periodSeconds) {
            periodLeft = rx.qtyPerPeriod - rx.dispensedInPeriod;
        }
        return periodLeft < rx.remainingQty ? periodLeft : rx.remainingQty;
    }

    /// When the next refill period opens (0 if units are available now or there is no timing rule).
    function nextRefillAt(uint256 id) external view returns (uint64) {
        Prescription storage rx = prescriptions[id];
        if (rx.periodSeconds == 0 || rx.periodStart == 0) return 0;
        if (rx.dispensedInPeriod < rx.qtyPerPeriod) return 0;
        uint64 next = rx.periodStart + rx.periodSeconds;
        return block.timestamp >= next ? 0 : next;
    }

    function prescriptionsOfPatient(address patient) external view returns (uint256[] memory) {
        return _byPatient[patient];
    }

    function prescriptionsOfDoctor(address doctor) external view returns (uint256[] memory) {
        return _byDoctor[doctor];
    }

    function getDoctors() external view returns (address[] memory) {
        return doctorList;
    }

    function getPharmacies() external view returns (address[] memory) {
        return pharmacyList;
    }

    // ------------------------------------------------------------------
    // Internal
    // ------------------------------------------------------------------

    function _checkDispensable(Prescription storage rx, uint32 qty) internal view returns (string memory) {
        if (rx.status == Status.None) return "Unknown prescription";
        if (rx.status == Status.Revoked) return "Prescription revoked";
        if (rx.status == Status.Completed) return "Prescription fully dispensed";
        if (block.timestamp > rx.expiresAt) return "Prescription expired";
        if (!doctors[rx.doctor].active) return "Prescribing doctor is suspended";
        if (qty == 0) return "Quantity must be > 0";
        if (qty > rx.remainingQty) return "Exceeds remaining quantity";

        if (rx.periodSeconds > 0 && rx.periodStart != 0 && block.timestamp < rx.periodStart + rx.periodSeconds) {
            if (rx.dispensedInPeriod + qty > rx.qtyPerPeriod) return "Too early for refill";
        } else if (qty > rx.qtyPerPeriod) {
            return "Exceeds quantity per refill";
        }
        return "";
    }

    function _toEthSigned(bytes32 hash) internal pure returns (bytes32) {
        return keccak256(abi.encodePacked("\x19Ethereum Signed Message:\n32", hash));
    }

    function _recover(bytes32 digest, bytes calldata sig) internal pure returns (address) {
        require(sig.length == 65, "Bad signature length");
        bytes32 r = bytes32(sig[0:32]);
        bytes32 s = bytes32(sig[32:64]);
        uint8 v = uint8(sig[64]);
        if (v < 27) v += 27;
        require(v == 27 || v == 28, "Bad signature v");
        require(uint256(s) <= 0x7FFFFFFFFFFFFFFFFFFFFFFFFFFFFFFF5D576E7357A4501DDFE92F46681B20A0, "Bad signature s");
        address signer = ecrecover(digest, v, r, s);
        require(signer != address(0), "Bad signature");
        return signer;
    }
}
