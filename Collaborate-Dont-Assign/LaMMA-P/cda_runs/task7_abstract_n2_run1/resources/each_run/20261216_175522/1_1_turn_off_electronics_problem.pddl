(define (problem turn_off_electronics_problem)
  (:domain robot2)
  (:objects
    robot2 - robot
    tv livingRoom - object ; Added livingRoom as an object
  )
  (:init
    (at robot2 livingRoom)
    (inaction robot2) ; Assuming initial state includes inaction status, modify if necessary
    (switch-on robot2 tv) ; Assuming initial state of tv being on for the switch-off goal to make sense
  )
  (:goal
    (and
      (switch-off robot2 tv)
      # Add switch-off conditions for other electronics if needed
    )
  )
)