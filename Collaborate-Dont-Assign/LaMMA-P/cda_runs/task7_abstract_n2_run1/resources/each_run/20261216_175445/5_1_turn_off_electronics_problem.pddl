(define (problem turn_off_electronics_problem)
  (:domain robot2)
  (:objects
    robot2 - robot
    tv - object
    # Add other electronic devices if needed
  )
  (:init
    (at robot2 livingRoom)
    (inaction robot2) ; Assuming initial state includes inaction status, modify if necessary
    # Add initial states for electronics being on if applicable, e.g., (switch-on robot2 tv)
  )
  (:goal
    (and
      (switch-off robot2 tv)
      # Add switch-off conditions for other electronics if needed
    )
  )
)