(define (problem switch_on_coffee_machine_problem)
  (:domain robot1)
  (:objects
    robot1 - robot
    coffeeMachine - object
    counterTop - object
  )
  (:init
    (at robot1 counterTop)
    (at-location coffeeMachine counterTop)
    ;; Remove inaction since it conflicts with action preconditions that require not inaction.
  )
  (:goal
    (and
      (switch-on robot1 coffeeMachine)
    )
  )
)