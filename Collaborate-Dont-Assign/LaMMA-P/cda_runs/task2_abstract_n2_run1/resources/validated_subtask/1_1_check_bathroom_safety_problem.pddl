(define (problem check_bathroom_safety_problem) 
(:domain robot2) 
(:objects
   Robot2 - robot
   Bathroom - object)

(:init
(at Robot2 Bathroom) 
(not (inaction Robot2)))

(:goal (and 
    ;; Assuming you want to check if something related to safety has been completed,
    ;; you need to use predicates defined in your domain.
    ;; For example, if you want to ensure it is cleaned:
    (cleaned Robot2 Bathroom)
))
)